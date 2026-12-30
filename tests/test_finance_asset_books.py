"""The fixed asset schedule from the month's books, with the asset register optional (24 Dec 2026).

Real services and PostgreSQL over a stored company read, as the report preparation stores it. Every account and figure is made up.
"""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.core.evidence_access import public_evidence
from apps.core.models import Evidence
from apps.core.services import add_evidence, event
from apps.finance import asset_books, intuit_connection as oauth, ledger_layout, report_gaps, report_ledger
from apps.finance.report_models import ReportLedgerLayout

from .test_finance_report_gaps import PERIOD, GapCase, made_up_books


def account(key, name, kind, closing, opening=None, months=()):
    return dict(id=key, name=name, number=key, unique=True, type=kind, closing=closing, opening=opening, monthly=list(months), journal=None)


def asset_accounts():
    return [
        account('601', 'Motor Vehicles', 'Fixed Asset', '900.00', '600.00'),
        account('602', 'Accumulated Depreciation - Motor Vehicles', 'Fixed Asset', '-300.00', '-100.00'),
        account('603', 'Office Equipment', 'Fixed Asset', '400.00'),
        account('604', 'Computer Kit', 'Fixed Asset', '200.00', '200.00'),
        account('605', 'Software', 'Other Asset', '500.00', '500.00'),
        account('606', 'Security deposits', 'Other Asset', '50.00', '50.00'),
        account('701', 'Depreciation expense', 'Expense', '150.00', months=['150.00']),
    ]


def books(fixed='1200.00', extra=()):
    data = made_up_books()
    data['accounts'] += [*asset_accounts(), *extra]
    data['controls'] = {'values': {'fixed_assets': fixed}, 'checks': {'assets': True}}
    return data


CHOICES = [{'id': '604', 'asset': 'furniture', 'part': 'cost'}, {'id': '606', 'asset': None, 'part': 'outside'}]


class AssetBooksTests(GapCase):
    def url(self, tail=''):
        return f'{self.base}/month/{PERIOD}/assets{tail}'

    def page(self, actor=None, status=200):
        self.client.force_login(actor or self.lead)
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, status, response.content[:300])
        return response.json()

    def confirm(self, choices=CHOICES, status=200):
        page = self.page()
        response = self.post(self.url('/accounts'), shown=page['accounts_pin'], choices=choices)
        self.assertEqual(response.status_code, status, response.content[:300])
        return response.json()

    def approve(self, pin, status=200):
        self.client.force_login(self.lead)
        response = self.post(self.url('/approve'), pin=pin)
        self.assertEqual(response.status_code, status, response.content[:300])
        return response.json()

    def card(self, key='ppe', actor=None):
        self.client.force_login(actor or self.lead)
        hub = self.client.get(f'{self.base}/month/{PERIOD}').json()['hub']
        return next(row for row in hub['inputs'] + hub['reports'] if row['key'] == key)

    @staticmethod
    def column(page, table, key):
        found = next(t for t in page['schedule']['tables'] if t['key'] == table)
        cells = next(c for c in found['columns'] if c['key'] == key)['cells']
        return {line: (cell['amount'] if cell['state'] == 'amount' else cell['state']) for line, cell in cells.items()}

    def test_chidi_places_what_the_names_make_clear_and_leaves_the_rest(self):
        self.read_books(books())
        page = self.page()
        placed = {row['id']: (row['asset'], row['part']) for row in page['accounts']}
        self.assertEqual(placed, {'601': ('motor', 'cost'), '602': ('motor', 'accumulated'), '603': ('office', 'cost'),
                                  '604': (None, None), '605': ('software', 'cost'), '606': (None, None), '701': ('tangible', 'charge')})
        self.assertEqual(page['hold'], 'Confirm the account list first.')
        self.approve(page['pin'], status=422)
        self.confirm(choices=[], status=422)

    def test_a_plain_name_gets_a_suggestion_the_unclear_ones_come_first_and_empty_accounts_are_not_asked_about(self):
        extra = [
            account('611', 'Acme Mobile App', 'Fixed Asset', '70.00', '70.00'),
            account('612', 'Accumulated Amortisation of Intangibles', 'Fixed Asset', '-20.00', '-20.00'),
            account('613', 'Impairment on Placements', 'Fixed Asset', '-5.00', '-5.00'),
            account('614', 'Deferred Tax Assets', 'Fixed Asset', '15.00', '15.00'),
            account('615', 'Disposal of Apps', 'Fixed Asset', '3.00', '3.00'),
            account('616', 'Old Van Project', 'Fixed Asset', '0.00', '0.00'),
            account('617', 'Building Investment', 'Fixed Asset', '0.00', '8.00'),
            account('618', 'New Kit', 'Fixed Asset', None, None),
            account('619', 'Office Equipement', 'Fixed Asset', '1.00', '1.00'),
        ]
        self.read_books(books(extra=extra))
        rows = self.page()['accounts']
        placed = {row['id']: (row['asset'], row['part']) for row in rows}
        self.assertEqual({k: v for k, v in placed.items() if k > '610' and k < '700'}, {
            '611': ('software', 'cost'), '612': ('intangible', 'accumulated'), '613': (None, 'outside'), '614': (None, 'outside'),
            '615': (None, None), '617': ('building', 'cost'), '618': (None, None), '619': ('office', 'cost')})
        self.assertNotIn('616', placed)   # 0 at both ends; an unknown balance (618) is still asked about
        self.assertEqual([row['placed'] for row in rows], sorted(row['placed'] for row in rows))

    def test_the_matched_workbook_line_decides_over_the_name(self):
        """An account can be named like software and still belong on another line of the balance sheet (P80)."""
        extra = [account('621', 'Other App', 'Fixed Asset', '70.00', '70.00'), account('622', 'Own App', 'Fixed Asset', '30.00', '30.00'),
                 account('623', 'New App', 'Fixed Asset', '10.00', '10.00')]
        rows = {'621': 37, '622': 31}   # rows of the matched workbook: other assets, intangible assets; 623 is not in it
        salt = 'f' * 40
        ReportLedgerLayout.objects.create(case=self.case, company=report_ledger.company_key(oauth.options()), sha256='9' * 64,
                                          rows={'salt': salt, 'rows': {ledger_layout.tag(salt, n): [row, ''] for n, row in rows.items()}})
        self.read_books(books(extra=extra))
        placed = {row['id']: (row['asset'], row['part']) for row in self.page()['accounts']}
        self.assertEqual({k: placed[k] for k in ('621', '622', '623')},
                         {'621': (None, 'outside'), '622': ('software', 'cost'), '623': ('software', 'cost')})
        self.confirm()   # what the Finance Lead saw is what is confirmed
        self.assertTrue(all(row['confirmed'] for row in self.page()['accounts']))

    def test_an_account_already_confirmed_stays_listed_when_it_empties(self):
        self.read_books(books())
        self.confirm()
        later = books(fixed='1000.00')
        next(a for a in later['accounts'] if a['id'] == '604').update(opening='0.00', closing='0.00')
        self.read_books(later)
        row = next(row for row in self.page()['accounts'] if row['id'] == '604')
        self.assertEqual((row['asset'], row['confirmed']), ('furniture', True))

    def test_the_schedule_keeps_unknown_unknown_and_shows_a_difference(self):
        self.read_books(books())
        page = self.confirm()
        motor = self.column(page, 'tangible', 'motor')
        self.assertEqual((motor['cost_opening'], motor['cost_change'], motor['cost_closing']), ('600.00', '300.00', '900.00'))
        self.assertEqual((motor['accumulated_opening'], motor['accumulated_closing'], motor['net_closing']), ('100.00', '300.00', '600.00'))
        # one depreciation account for everything: the types do not say which was theirs
        self.assertEqual((motor['charge'], motor['accumulated_other']), ('unsplit', 'unsplit'))
        office = self.column(page, 'tangible', 'office')
        self.assertEqual((office['cost_opening'], office['cost_change'], office['net_opening'], office['net_closing']),
                         ('unknown', 'unknown', 'unknown', '400.00'))
        total = self.column(page, 'tangible', 'total')
        self.assertEqual((total['cost_closing'], total['cost_opening'], total['charge'], total['month_charge'], total['net_closing']),
                         ('1500.00', 'unknown', '150.00', '150.00', '1200.00'))
        self.assertEqual(self.column(page, 'intangible', 'software')['net_closing'], '500.00')
        checks = {c['key']: c for c in page['schedule']['checks']}
        self.assertEqual((checks['books']['state'], checks['charge']['state'], checks['charge']['blocks']), ('agrees', 'differs', False))
        self.assertIn('Difference: ₦50.00', checks['charge']['text'])
        self.assertIn('Office Equipment', page['schedule']['missing'][0])
        self.assertIsNone(page['hold'])

    def test_what_does_not_add_up_to_the_books_blocks_the_review(self):
        self.read_books(books(fixed='1300.00'))
        page = self.confirm()
        self.assertIn('a difference of ₦100.00', page['hold'])
        self.approve(page['pin'], status=422)
        self.assertIsNone(asset_books.reviewed(self.case, PERIOD))

    def test_the_finance_lead_reviews_and_the_report_gap_closes_until_the_books_change(self):
        self.read_books(books())
        page = self.confirm()
        self.assertEqual(self.card()['action']['label'], 'Review the schedule')
        self.assertIn('register', [m['key'] for m in self.card('accounts')['missing']])
        self.approve('0' * 64, status=422)
        reviewed = self.approve(page['pin'])
        self.assertFalse(reviewed['reviewed']['changed'])
        self.approve(page['pin'])
        self.assertEqual(Evidence.objects.filter(case=self.case, kind=asset_books.REVIEW).count(), 1)
        self.assertEqual(self.card()['state'], 'ready')
        self.assertRegex(self.card()['text'], r'From the books, through \d{1,2} [A-Z][a-z]{2} \d{4}\.$')
        self.assertNotIn('register', [m['key'] for m in self.card('accounts')['missing']])
        self.assertIn(report_gaps.BOOKS_ASSETS, report_gaps.lines_in(self.case, PERIOD))
        # a newer read with another figure: the review stays on record, but the gap is open again
        changed = books(fixed='1250.00')
        changed['accounts'][next(i for i, a in enumerate(changed['accounts']) if a['id'] == '601')]['closing'] = '950.00'
        self.read_books(changed)
        self.assertTrue(self.page()['reviewed']['changed'])
        self.assertEqual(self.card()['state'], 'attention')
        self.assertNotIn('register', report_gaps.lines_in(self.case, PERIOD))

        self.read_books(dict(books(), complete=False))
        self.assertTrue(self.page()['reviewed']['changed'])
        self.read_books({'period': PERIOD, 'error': 'unavailable'})
        self.assertTrue(asset_books.reviewed(self.case, PERIOD)[1])
        self.assertNotIn('register', report_gaps.lines_in(self.case, PERIOD))

    def test_confirmation_binds_reading_and_review_binds_offsetting_balances(self):
        self.read_books(books())
        shown = self.page()['accounts_pin']
        self.read_books(books())
        self.assertEqual(self.post(self.url('/accounts'), shown=shown, choices=CHOICES).status_code, 422)
        data = books(extra=[account('607', 'Motor Vehicles II', 'Fixed Asset', '100.00', '100.00')], fixed='1300.00')
        self.read_books(data)
        page = self.confirm()
        for row in data['accounts']:
            if row['id'] in ('601', '607'):
                row['closing'] = '850.00' if row['id'] == '601' else '150.00'
        self.read_books(data)
        self.assertNotEqual(self.page()['pin'], page['pin'])
        self.approve(page['pin'], status=422)

    def test_reconnecting_without_a_read_keeps_an_intermediate_correction_open(self):
        def reconnect():
            self.consent.generation = uuid4()
            self.consent.configuration = oauth.fingerprint(oauth.options())
            self.consent.save()
            self.tag = report_ledger.grant(self.lead, self.case)[2]
            # Historical connection events predate explicit company keys.
            event(self.admin, self.case, 'finance.intuit_connected', generation=str(self.consent.generation))

        self.read_books(books())
        self.approve(self.confirm()['pin'])
        reconnect()
        correction = books(fixed='1250.00')
        next(a for a in correction['accounts'] if a['id'] == '601')['closing'] = '950.00'
        self.read_books(correction)
        self.assertTrue(asset_books.reviewed(self.case, PERIOD)[1])
        with patch.dict('os.environ', PSL_QBO_REALM_ID='456'):
            reconnect()
            self.read_books(books())  # another company cannot supersede the correction
        reconnect()
        self.assertTrue(self.page()['reviewed']['changed'])
        self.read_books(dict(books(), complete=False))
        self.assertNotIn(report_gaps.BOOKS_ASSETS, report_gaps.lines_in(self.case, PERIOD))
        self.assertNotIn('register', report_gaps.lines_in(self.case, PERIOD))
        self.read_books(books())
        self.assertFalse(asset_books.reviewed(self.case, PERIOD)[1])

    def test_zero_fixed_asset_control_and_empty_accounts_with_depreciation_can_be_approved(self):
        data = made_up_books()
        fixed = account('601', 'Motor Vehicles', 'Fixed Asset', '0.00', '0')
        data['accounts'] += [fixed, asset_accounts()[-1]]
        data['controls'] = {'values': {'fixed_assets': '0.00'}, 'checks': {'assets': True}}
        self.read_books(data)
        page = self.confirm([])
        self.assertEqual([row['id'] for row in page['accounts']], ['701'])
        self.assertIsNone(page['hold'])
        self.assertFalse(self.approve(page['pin'])['reviewed']['changed'])
        fixed['closing'] = None
        self.read_books(data)
        page = self.page()   # unknown and zero are the same money to a signed month
        self.assertEqual((page['reviewed']['changed'], page['hold']), (False, None))

    def test_an_unsigned_month_with_no_closing_balance_cannot_be_approved(self):
        data = made_up_books()
        data['accounts'] += [account('601', 'Motor Vehicles', 'Fixed Asset', None, '0'), asset_accounts()[-1]]
        data['controls'] = {'values': {'fixed_assets': '0.00'}, 'checks': {'assets': True}}
        self.read_books(data)
        page = self.confirm([{'id': '601', 'asset': 'motor', 'part': 'cost'}])
        self.assertIn('no balance', page['hold'])
        self.approve(page['pin'], status=422)

    def test_disconnected_and_expired_consents_keep_history_but_cannot_approve(self):
        self.read_books(books())
        page = self.confirm()
        self.approve(page['pin'])
        for status in ('connected', 'disconnected'):
            oauth.IntuitConnection.objects.filter(pk=self.consent.pk).update(
                status=status, refresh_until=timezone.now() - timedelta(days=1), configuration=oauth.fingerprint(oauth.options()) if status == 'connected' else '')
            historical = self.page()
            self.assertIsNone(historical['accounts_pin'])
            self.assertFalse(historical['reviewed']['changed'])
            self.assertEqual(historical['schedule'], page['schedule'])
            self.assertFalse(asset_books.reviewed(self.case, PERIOD)[1])
            self.approve(page['pin'], status=422)

    def test_fixed_assets_include_software_and_amortisation_and_digest_ignores_scale_and_order(self):
        data = books(fixed='1250.00', extra=[account('611', 'Software', 'Fixed Asset', '70.00', '70.00'),
                                            account('612', 'Accumulated Amortisation of Software', 'Fixed Asset', '-20.00', '-20.00')])
        self.read_books(data)
        page = self.confirm()
        self.assertIsNone(page['hold'])
        self.approve(page['pin'])
        data['accounts'].reverse()
        for row in data['accounts']:
            for key in ('opening', 'closing'):
                if row[key] is not None:
                    row[key] = row[key].removesuffix('.00')
        self.read_books(data)
        updated = self.page()
        self.assertEqual(page['pin'], updated['pin'])
        self.assertFalse(updated['reviewed']['changed'])

    def test_excluded_fixed_asset_does_not_reconcile(self):
        self.read_books(books())
        page = self.confirm([*CHOICES, {'id': '601', 'part': 'outside', 'asset': None}])
        self.assertIn('left out', page['hold'])
        self.approve(page['pin'], status=422)

    def elsewhere_books(self, app='70.00', fixed='1310.00'):
        """QuickBooks files both under fixed assets; the balance sheet keeps the app on its other assets line, and the last has no line."""
        salt = 'e' * 40
        ReportLedgerLayout.objects.get_or_create(
            case=self.case, company=report_ledger.company_key(oauth.options()), sha256='8' * 64,
            defaults={'rows': {'salt': salt, 'rows': {ledger_layout.tag(salt, '621'): [37, '']}}})
        return self.read_books(books(fixed=fixed, extra=[account('621', 'Client App', 'Fixed Asset', app, '70.00'),
                                                         account('631', 'Impairment on receivables', 'Fixed Asset', '40.00', '40.00')]))

    def test_what_the_balance_sheet_keeps_on_another_line_is_named_and_never_blocks(self):
        self.elsewhere_books()
        page = self.confirm()
        placed = {row['id']: row['part'] for row in page['accounts']}
        self.assertEqual((placed['621'], placed['631'], page['hold']), ('outside', 'outside', None))
        check = next(c for c in page['schedule']['checks'] if c['key'] == 'books')
        self.assertEqual((check['state'], check['blocks']), ('agrees', False))
        for words in ('Both show ₦1,310.00.', '₦110.00', 'Client App', 'Impairment on receivables'):
            self.assertIn(words, check['text'])
        self.approve(page['pin'])
        self.assertFalse(self.page()['reviewed']['changed'])
        self.assertEqual(self.card()['state'], 'ready')
        self.elsewhere_books(app='75.00', fixed='1315.00')   # its amount is still one of the books' figures
        self.assertTrue(self.page()['reviewed']['changed'])

    def test_the_amount_on_other_lines_still_has_to_add_up(self):
        self.elsewhere_books(fixed='1400.00')
        page = self.confirm()
        self.assertIn('a difference of ₦90.00', page['hold'])
        self.approve(page['pin'], status=422)

    def test_new_words_or_rules_in_the_code_do_not_reopen_an_approved_month(self):
        read = self.read_books(books())
        page = self.confirm()
        self.approve(page['pin'])
        older = {'read_id': read.pk, 'accounts': page['accounts'], 'figures': 'older-digest', 'figures_version': 3,
                 'schedule': dict(page['schedule'], notes=['Older words.'], checks=[])}
        stricter = [{'key': 'books', 'title': 'New words', 'state': 'differs', 'blocks': True, 'text': 'A newer rule.'}]
        with patch.object(asset_books, 'checks', return_value=stricter):
            self.assertFalse(self.page()['reviewed']['changed'])
            self.assertFalse(asset_books._changed(self.case, PERIOD, older))
        self.assertFalse(asset_books._changed(self.case, PERIOD, older))

    def test_legacy_review_compares_original_evidence_without_rehashing_the_signed_value(self):
        read = self.read_books(books())
        page = self.confirm()
        record = {'read_id': read.pk, 'accounts': page['accounts'], 'schedule': page['schedule'], 'figures': 'legacy-digest'}
        self.assertFalse(asset_books._changed(self.case, PERIOD, record))
        self.assertEqual(record['figures'], 'legacy-digest')
        changed = books(fixed='1250.00')
        next(a for a in changed['accounts'] if a['id'] == '601')['closing'] = '950.00'
        self.read_books(changed)
        self.assertTrue(asset_books._changed(self.case, PERIOD, record))

    def test_another_realm_cannot_reuse_a_review_or_placements(self):
        self.read_books(books())
        self.approve(self.confirm()['pin'])
        self.assertTrue(asset_books.reviewed(self.case, PERIOD))
        with patch.dict('os.environ', PSL_QBO_REALM_ID='456'):
            cfg = oauth.options()
            oauth.IntuitConnection.objects.filter(pk=self.consent.pk).update(configuration=oauth.fingerprint(cfg))
            self.tag = report_ledger.grant(self.lead, self.case)[2]
            self.read_books(books())
            self.assertEqual(asset_books.review_record(self.case, PERIOD), (None, None))
            self.assertFalse(asset_books.confirmed(self.case, cfg))
            self.assertFalse(asset_books.reviewed(self.case, PERIOD))

    def software_on_the_equipment_line(self, line='equipment'):
        salt = 'd' * 40
        placed = next(row for row, name in ledger_layout.POSITION_ROWS.items() if name == line)
        ReportLedgerLayout.objects.create(case=self.case, company=report_ledger.company_key(oauth.options()), sha256='7' * 64,
                                          rows={'salt': salt, 'rows': {ledger_layout.tag(salt, '605'): [placed, '']}})

    def test_a_new_workbook_layout_asks_about_the_account_without_reopening_a_signed_month(self):
        self.read_books(books())
        self.confirm()
        self.software_on_the_equipment_line()
        page = self.page()   # not signed yet: asked again
        row = next(a for a in page['accounts'] if a['id'] == '605')
        self.assertEqual((row['confirmed'], row['asset'], row['line']), (False, None, 'equipment'))
        self.confirm([*CHOICES, {'id': '605', 'asset': 'office', 'part': 'cost'}])
        signed = self.page()
        self.approve(signed['pin'])
        ReportLedgerLayout.objects.all().delete()
        page = self.page()
        self.assertFalse(page['reviewed']['changed'])
        self.assertEqual(page['schedule'], signed['schedule'])
        self.assertEqual(self.card()['state'], 'ready')

    def test_confirming_after_a_new_layout_that_agrees_leaves_a_signed_month_reviewed(self):
        signed = self.signed_month(books())
        self.software_on_the_equipment_line(line='intangibles')
        self.confirm([])
        self.assertEqual(Evidence.objects.filter(case=self.case, kind=asset_books.PLACEMENTS).count(), 2)
        page = self.page()
        self.assertEqual((page['reviewed']['changed'], page['reviewed']['list_changed'], page['pin']), (False, False, signed['pin']))
        self.assertEqual(self.card()['state'], 'ready')

    def assert_stands(self, signed):
        page = self.page()
        self.assertEqual((page['reviewed']['changed'], page['reviewed']['list_changed']), (False, False))
        self.assertEqual((page['schedule'], page['pin'], page['hold']), (signed['schedule'], signed['pin'], None))
        self.assertTrue(all(row['confirmed'] for row in page['accounts']))
        self.assertEqual({r['id']: (r['name'], r['asset'], r['part']) for r in page['accounts']},
                         {r['id']: (r['name'], r['asset'], r['part']) for r in signed['accounts']})
        return page

    def signed_month(self, data):
        self.read_books(data)
        signed = self.confirm()
        self.approve(signed['pin'])
        return signed

    def test_renaming_renumbering_or_an_empty_account_does_not_reopen_a_signed_month(self):
        dormant = account('640', 'Land', 'Fixed Asset', None, None)
        signed = self.signed_month(books(extra=[dict(dormant, closing='0.00', opening='0.00')]))
        later = books(extra=[dormant, account('641', 'Spare Vehicle', 'Fixed Asset', '0.00', None)])
        for row in later['accounts']:
            if row['id'] == '601':
                row.update(name='Motor Vehicles pool', number='9601')
            if row['id'] == '701':
                row['name'] = 'Wear and tear'   # no longer named like depreciation: the same money all the same
        self.read_books(later)
        page = self.assert_stands(signed)
        self.assertIn('601', [r['id'] for r in page['current_accounts'] if not r['confirmed']])
        self.client.force_login(self.lead)
        from apps.finance.report_books import Book
        book = Book(self.client.get(self.url('/export')).content)
        self.assertNotIn('before', str(book.value('PPE movement', 'A2')))

    def test_a_dormant_account_placed_in_a_later_month_does_not_reopen_the_earlier_one(self):
        signed = self.signed_month(books(extra=[account('640', 'Land', 'Fixed Asset', '0.00', '0.00')]))
        cfg = oauth.options()
        saved = dict(asset_books.confirmed(self.case, cfg),
                     **{'640': {'line': None, 'name': 'Land', 'type': 'Fixed Asset', 'asset': 'land', 'part': 'cost'}})
        import json
        row = add_evidence(self.lead, self.case.pk, asset_books.PLACEMENTS, json.dumps({'accounts': saved}),
                           f'{asset_books.PLACEMENTS_SOURCE}:{report_ledger.company_key(cfg)}')
        event(self.lead, self.case, asset_books.CONFIRMED, evidence_id=row.pk, sha256=row.sha256, period='2026-12')
        self.assert_stands(signed)

    def test_new_money_in_an_account_reopens_a_signed_month(self):
        self.signed_month(books())
        self.read_books(books(fixed='1300.00', extra=[account('650', 'Buildings', 'Fixed Asset', '100.00', None)]))
        self.assertEqual((self.page()['reviewed']['changed'], self.page()['reviewed']['list_changed']), (True, False))

    def test_changing_the_list_on_a_signed_months_own_page_asks_for_approval_again(self):
        signed = self.signed_month(books())
        change = [{'id': '605', 'asset': 'brand', 'part': 'cost'}]
        self.confirm(change)
        page = self.page()
        self.assertEqual((page['reviewed']['changed'], page['reviewed']['list_changed']), (True, True))
        self.assertNotEqual(page['pin'], signed['pin'])
        self.assertEqual(self.card()['text'].split(' changed after')[0], 'The account list')
        again = self.approve(page['pin'])
        self.assertEqual((again['reviewed']['changed'], again['reviewed']['list_changed']), (False, False))
        self.assertEqual(Evidence.objects.filter(case=self.case, kind=asset_books.REVIEW).count(), 2)

    def test_a_choice_changed_and_put_back_leaves_a_signed_month_reviewed(self):
        signed = self.signed_month(books())
        self.confirm([{'id': '605', 'asset': 'brand', 'part': 'cost'}])
        self.confirm([{'id': '605', 'asset': 'software', 'part': 'cost'}])
        self.assert_stands(signed)
        self.assertEqual(self.card()['state'], 'ready')

    def test_an_account_added_on_a_signed_months_own_page_asks_for_approval_only_when_it_holds_money(self):
        wear = account('702', 'Wear and tear', 'Expense', '25.00', months=['25.00'])
        idle = account('703', 'Plant wear', 'Expense', '0.00', months=['0.00'])
        signed = self.signed_month(books(extra=[wear, idle]))
        self.read_books(books(extra=[wear, dict(idle, name='Amortisation of plant')]))
        self.confirm([{'id': '703', 'asset': 'software', 'part': 'charge'}])
        self.assert_stands(signed)
        self.read_books(books(extra=[dict(wear, name='Amortisation'), dict(idle, name='Amortisation of plant')]))
        self.assert_stands(signed)  # the new name alone reopens nothing
        self.confirm([{'id': '702', 'asset': 'software', 'part': 'charge'}])
        page = self.page()
        self.assertEqual((page['reviewed']['changed'], page['reviewed']['list_changed']), (True, True))
        self.assertIn('702', [row['id'] for row in page['accounts']])
        self.approve(page['pin'])
        self.assertEqual(self.card()['state'], 'ready')

    def test_confirming_after_a_rename_with_nothing_changed_leaves_a_signed_month_reviewed(self):
        self.signed_month(books())
        later = books()
        next(a for a in later['accounts'] if a['id'] == '601')['name'] = 'Motor Vehicles pool'
        self.read_books(later)
        self.confirm([])
        page = self.page()
        self.assertEqual((page['reviewed']['changed'], page['reviewed']['list_changed']), (False, False))
        self.assertEqual(self.card()['state'], 'ready')

    def test_the_confirmed_list_is_kept_and_only_new_or_renamed_accounts_are_asked_again(self):
        self.read_books(books())
        self.confirm()
        later = books(extra=[account('607', 'Buildings', 'Fixed Asset', '10.00', '10.00')], fixed='1210.00')
        next(a for a in later['accounts'] if a['id'] == '601')['name'] = 'Motor Vehicles pool'
        self.read_books(later)
        rows = {row['id']: row for row in self.page()['accounts']}
        self.assertEqual(sorted(k for k, row in rows.items() if not row['confirmed']), ['601', '607'])
        self.assertEqual((rows['604']['asset'], rows['606']['part']), ('furniture', 'outside'))
        self.assertEqual((rows['607']['asset'], rows['607']['part']), ('building', 'cost'))

    def test_the_card_starts_from_the_books_and_never_asks_for_a_register(self):
        card = self.card()
        self.assertEqual((card['state'], card['needs'], card['action']), ('not_started', None, None))
        self.assertIn('complete read', card['text'])
        self.assertEqual(card['register']['source'], None)
        self.read_books(books())
        card = self.card()
        self.assertEqual((card['action']['label'], card['needs']), ('Prepare the schedule', None))
        self.assertEqual(card['action']['url'], f'/finance/reports/assets?case={self.case.pk}&period={PERIOD}')

    def test_only_the_finance_lead_reads_it_and_a_record_added_by_hand_is_not_a_review(self):
        self.read_books(books())
        self.confirm()
        forged = add_evidence(self.lead, self.case.pk, asset_books.REVIEW, '{"figures":"x"}', f'{asset_books.REVIEW_SOURCE}:{PERIOD}')
        self.assertIsNone(asset_books.reviewed(self.case, PERIOD))
        self.assertFalse(public_evidence(Evidence.objects.filter(pk=forged.pk)).exists())
        self.page(actor=self.admin, status=404)   # no access to the case at all
        with self.assertRaises((ValidationError, Exception)):
            asset_books.approve(self.admin, self.case, PERIOD, 'x')

    def test_the_excel_file_has_the_layout_the_checks_and_no_zero_for_what_is_unknown(self):
        self.read_books(books())
        self.confirm()
        self.client.force_login(self.lead)
        response = self.client.get(self.url('/export'))
        self.assertEqual(response.status_code, 200, response.content[:200])
        from apps.finance.report_books import Book
        book = Book(response.content)
        self.assertEqual(set(book.paths), {'PPE movement', 'Intangible asset movement', 'Checks'})
        self.assertEqual(book.value('PPE movement', 'B4'), 'Motor vehicle')
        cells = [str(book.value('PPE movement', f'C{n}')) for n in range(5, 25)]
        self.assertIn('Not in yet', cells)

    def test_a_month_with_nothing_posted_is_nought_and_says_so(self):
        data = books()
        next(a for a in data['accounts'] if a['id'] == '701')['monthly'] = [None]
        self.read_books(data)
        page = self.confirm()
        total = next(c for t in page['schedule']['tables'] if t['key'] == 'tangible' for c in t['columns'] if c['key'] == 'total')
        self.assertEqual(total['cells']['month_charge'], {'state': 'amount', 'amount': '0', 'note': 'No postings in QuickBooks this month'})
        self.assertIsNone(total['cells']['charge']['note'])
        self.client.force_login(self.lead)
        from apps.finance.report_books import Book
        book = Book(self.client.get(self.url('/export')).content)
        notes = ' '.join(str(book.value(sheet, f'{column}{n}')) for sheet in ('PPE movement', 'Intangible asset movement')
                         for column in 'ABCDEFG' for n in range(1, 32))
        self.assertIn('Total: No postings in QuickBooks this month', notes)
        self.assertIn('QuickBooks has no account for this', notes)

    def test_a_read_stored_without_the_fixed_asset_total_still_opens(self):
        data = books()
        del data['controls']['values']['fixed_assets']
        self.read_books(data)
        page = self.confirm()
        check = next(c for c in page['schedule']['checks'] if c['key'] == 'books')
        self.assertEqual(check['state'], 'agrees')
        self.assertIn('no separate fixed asset total', check['text'])

    def test_an_opening_the_shared_rule_counts_as_nought_says_so_and_is_not_listed_as_missing(self):
        data = books()
        listed = sum(Decimal(a['opening']) for a in data['accounts'] if a['opening'] is not None)
        data['accounts'].append(account('900', 'Opening reserve', 'Equity', str(-listed), str(-listed)))
        self.read_books(data)
        page = self.confirm()
        words = 'Not in QuickBooks at the start of the year'
        office = next(c for t in page['schedule']['tables'] if t['key'] == 'tangible' for c in t['columns'] if c['key'] == 'office')
        self.assertEqual(office['cells']['cost_opening'], {'state': 'amount', 'amount': '0.00', 'note': words})
        self.assertEqual(page['schedule']['missing'], [])
        self.client.force_login(self.lead)
        from apps.finance.report_books import Book
        book = Book(self.client.get(self.url('/export')).content)
        notes = ' '.join(str(book.value('PPE movement', f'{column}{n}')) for column in 'ABCDEFG' for n in range(1, 32))
        self.assertIn(words, notes)
