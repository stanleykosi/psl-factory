"""4 Dec 2026: a discount agreed with the client on a commercial proposal, on real services and PostgreSQL.

PSL's worked example from its costing spreadsheet (used as test data only): project cost NGN 17,325,000, standard price
NGN 20,790,000, baseline price NGN 19,923,750 and floor price NGN 19,057,500 (20%, 15% and 10% over cost). The discounted
price is judged against those prices and the margin is shown over cost. A 10% discount gives NGN 18,711,000, 8.00% over
cost: below the floor price, so the proposal cannot go to the client until the CEO separately approves the below-floor
discount. 6% gives NGN 19,542,600, 12.80%: below baseline. 3% gives NGN 20,166,300, 16.40%: healthy.
"""
import uuid
from decimal import Decimal
from types import SimpleNamespace

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import TestCase

from adapters.costing import calculate
from apps.agents.models import CaseUpload
from apps.finance.billing import calculate as bill
from apps.pmo import commercial, proposal_discount as discount
from apps.pmo.discount_models import BelowFloorApproval, ProposalDiscount
from apps.pmo.rate_card import inputs_for, rule_from_rate_card
from apps.workflows import factory, factory_commercial
from tests.helpers import rev
from tests.test_factory_commercial import setup
from tests.test_rate_card import CARD, PROOFS

DAYS = {'pm_ba': 100, 'developer': 82, 'uiux': 25, 'qa': 30, 'infrastructure': 5}


def expected(result):
    return {key: result[key] for key in ('status', 'values', 'findings')}


def rate_card_values(card=CARD):
    rule = rule_from_rate_card(card, parameter_evidence=PROOFS, calculator_version='2026-06', source_locator='test',
                               owner_id=None, oracle_owner_id=None, owner_role='PMO', oracle_role='Finance')
    normal = inputs_for(card, DAYS, {})
    held = [dict(row, value=None) if row['key'] == 'days:qa' else row for row in normal]
    return {'rule': rule, 'scenarios': [
        {'key': 'normal', 'scenario': 'normal', 'inputs': normal, 'expected': expected(calculate(rule, normal))},
        {'key': 'unknown', 'scenario': 'exception', 'inputs': held, 'expected': expected(calculate(rule, held))}]}


def upload(f, actor=None, name='client-request.pdf'):
    actor = actor or f['actor']
    return CaseUpload.objects.create(case=f['case'], actor=actor, name=name, key=str(uuid.uuid4()), sha256='a' * 64,
                                     size=10).pk


class ProposalDiscountTests(TestCase):
    def make(self):
        self.assertEqual(connection.vendor, 'postgresql')
        f = setup(costing={'values': rate_card_values(), 'extra': (('ceo', 'CEO'),)})
        factory.run_until_wait(f['work'].pk)
        f['work'].refresh_from_db()
        f['revision'] = factory_commercial.proposal(f['work'])
        self.assertIsNotNone(f['revision'], f['work'].finding)
        return f

    def record(self, f, kind, value, actor=None, predecessor=None):
        actor = actor or f['actor']
        return discount.record(actor, f['case'].pk, f['revision'].pk, kind, value, 'The client asked for 10% off.',
                               [upload(f, actor)], uuid.uuid4(), rev(f['case']), predecessor)

    def approve_all(self, f):
        w = f['work']
        for role in commercial.ROLES:
            w.refresh_from_db()
            factory_commercial.decide(f['actor'], w.pk, w.revision, 'commercial', role, 'approve', 0, 'Checked the price')

    def test_standard_price_is_healthy_and_a_ten_percent_discount_falls_below_the_floor_until_the_ceo_approves(self):
        f = self.make()
        standard = discount.figures(f['revision'])
        self.assertEqual((standard['project_cost'], standard['price_before'], standard['price_after']),
                         ('17325000.00', '20790000.00', '20790000.00'))
        self.assertEqual((standard['margin_percent'], standard['label']), ('20.00', 'healthy'))
        self.assertEqual((standard['price_baseline'], standard['price_floor']), ('19923750.00', '19057500.00'))
        self.assertEqual(standard['bands'], {'standard': '20.00', 'baseline': '15.00', 'floor': '10.00'})

        row = self.record(f, 'percent', '10')
        self.assertEqual((row.figures['price_after'], row.figures['discount_amount']), ('18711000.00', '2079000.00'))
        self.assertEqual((row.figures['project_cost'], row.figures['margin_percent'], row.figures['label']),
                         ('17325000.00', '8.00', 'below_floor'))
        self.assertEqual(row.evidence.kind, discount.EVIDENCE_KIND)
        self.assertEqual(discount.below_floor_status(row), 'waiting')

        self.approve_all(f)
        w = f['work']
        factory.run_until_wait(w.pk)
        w.refresh_from_db()
        self.assertIsNone(factory_commercial.document(w))
        self.assertIn('Below floor (8.00% over cost', w.finding)
        with self.assertRaisesMessage(ValidationError, 'until the CEO approves the below-floor discount'):
            commercial.draft_submission(f['actor'], f['case'].pk, f['revision'].pk, f['template'].pk, rev(f['case']))
        with self.assertRaisesMessage(PermissionDenied, 'You recorded this discount'):
            discount.approve_below_floor(f['actor'], f['case'].pk, row.pk, 'Approved', rev(f['case']))
        with self.assertRaises(PermissionDenied):   # the costing owner is not the project's CEO
            discount.approve_below_floor(f['owner'], f['case'].pk, row.pk, 'Approved', rev(f['case']))
        with self.assertRaises(ValidationError):    # a note is required
            discount.approve_below_floor(f['ceo'], f['case'].pk, row.pk, ' ', rev(f['case']))
        self.assertFalse(BelowFloorApproval.objects.exists())

        approval = discount.approve_below_floor(f['ceo'], f['case'].pk, row.pk, 'Strategic client; accepted.',
                                                rev(f['case']))
        self.assertEqual(approval.figures['margin_percent'], '8.00')
        self.assertEqual(discount.below_floor_status(row), 'approved')
        self.assertIsNone(discount.hold(f['revision']))
        with self.assertRaisesMessage(ValidationError, 'already approved'):
            discount.approve_below_floor(f['ceo'], f['case'].pk, row.pk, 'Again', rev(f['case']))

        factory.run_until_wait(w.pk)
        w.refresh_from_db()
        version = factory_commercial.document(w)
        self.assertIsNotNone(version, w.finding)
        summary = next(s['text'] for s in version.payload['sections'] if s['heading'] == 'executive_summary')
        self.assertIn('Agreed price: NGN 18,711,000.00 (the standard price NGN 20,790,000.00 less a discount of 10%',
                      summary)
        self.assertIn(row.evidence_id, [source['id'] for source in version.source_manifest])
        with self.assertRaisesMessage(ValidationError, 'already drafted'):
            self.record(f, 'percent', '5', predecessor=row.pk)

    def test_three_percent_is_healthy_and_six_percent_below_baseline_both_through_the_normal_approvals_only(self):
        f = self.make()
        three = discount.figures(f['revision'], 'percent', '3')
        self.assertEqual((three['price_after'], three['margin_percent'], three['label']),
                         ('20166300.00', '16.40', 'healthy'))
        row = self.record(f, 'percent', '6')
        self.assertEqual((row.figures['price_after'], row.figures['margin_percent'], row.figures['label']),
                         ('19542600.00', '12.80', 'below_baseline'))
        self.assertEqual(discount.below_floor_status(row), 'not_needed')
        with self.assertRaisesMessage(ValidationError, 'within the floor'):
            discount.approve_below_floor(f['ceo'], f['case'].pk, row.pk, 'Approved', rev(f['case']))
        self.approve_all(f)
        factory.run_until_wait(f['work'].pk)
        f['work'].refresh_from_db()
        self.assertIsNotNone(factory_commercial.document(f['work']), f['work'].finding)

    def test_an_amount_discount_and_approvals_given_before_it_must_be_given_again(self):
        f = self.make()
        w = f['work']
        factory_commercial.decide(f['actor'], w.pk, w.revision, 'commercial', 'PM', 'approve', 0, 'Before the discount')
        row = self.record(f, 'amount', '623700')
        self.assertEqual((row.figures['price_after'], row.figures['label']), ('20166300.00', 'healthy'))
        w.refresh_from_db()
        with self.assertRaises((ValidationError, PermissionDenied)):
            factory_commercial.decide(f['actor'], w.pk, w.revision, 'commercial', 'PMO Lead', 'approve', 0, 'Next')
        with self.assertRaisesMessage(ValidationError, 'given before the client discount'):
            commercial.valid_approvals(f['revision'], ['PM'])
        w.refresh_from_db()
        factory_commercial.decide(f['actor'], w.pk, w.revision, 'commercial', 'PM', 'approve', 0, 'Covers the discount')
        self.assertEqual(len(commercial.valid_approvals(f['revision'], ['PM'])), 1)
        # A changed discount names the one it replaces; a stale predecessor is refused.
        with self.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
            self.record(f, 'percent', '2')
        successor = self.record(f, 'percent', '2', predecessor=row.pk)
        self.assertEqual(discount.current(f['revision']), successor)
        with self.assertRaisesMessage(ValidationError, 'given before the client discount'):
            commercial.valid_approvals(f['revision'], ['PM'])

    def test_only_the_projects_pm_records_and_wrong_values_are_refused(self):
        f = self.make()
        with self.assertRaises(PermissionDenied):
            self.record(f, 'percent', '10', actor=f['ceo'])
        for kind, value in (('percent', '0'), ('percent', '100'), ('amount', '20790000'), ('amount', '1.005'),
                            ('share', '5')):
            with self.assertRaises(ValidationError):
                self.record(f, kind, value)
        with self.assertRaisesMessage(ValidationError, 'Attach the client'):
            discount.record(f['actor'], f['case'].pk, f['revision'].pk, 'percent', '10', 'Asked', [], uuid.uuid4(),
                            rev(f['case']))
        with self.assertRaisesMessage(ValidationError, 'files you uploaded'):
            discount.record(f['actor'], f['case'].pk, f['revision'].pk, 'percent', '10', 'Asked',
                            [upload(f, f['owner'])], uuid.uuid4(), rev(f['case']))
        self.assertFalse(ProposalDiscount.objects.exists())

    def test_unknown_cost_or_margins_are_never_zero(self):
        self.assertEqual(discount.health(Decimal('100'), None, {'baseline': Decimal('115'), 'floor': Decimal('110')}),
                         (None, 'unknown'))   # an unknown cost leaves the label unknown too
        self.assertEqual(discount.health(Decimal('100'), Decimal('95'), None)[1], 'unknown')
        self.assertEqual(discount.health(Decimal('100'), Decimal('95'), {'baseline': None, 'floor': Decimal('90')})[1],
                         'unknown')
        self.assertEqual(discount.health(None, Decimal('95'), {'baseline': Decimal('115'), 'floor': Decimal('110')}),
                         (None, 'unknown'))
        # The synthetic calculator names no project cost and no margins: nothing is worked out or recorded.
        f = setup()
        factory.run_until_wait(f['work'].pk)
        f['work'].refresh_from_db()
        f['revision'] = factory_commercial.proposal(f['work'])
        self.assertEqual(discount.figures(f['revision'])['label'], 'unknown')
        with self.assertRaisesMessage(ValidationError, 'not known'):
            self.record(f, 'percent', '10')
        self.assertIsNone(discount.hold(f['revision']))

    def test_billing_stages_use_the_discounted_total(self):
        cov = SimpleNamespace(pk=7, currency='NGN', amount_basis='net_exclusive', completeness='complete')

        def values(contract, amounts):
            return {'D12.currency_amount_basis': [{'coverage_id': 7, 'currency': 'NGN', 'amount_basis': 'net_exclusive',
                                                   'contract_value': contract, 'decimal_places': 2}],
                    'D12.stage_terms': [{'coverage_id': 7, 'stage': stage, 'amount': amount, 'due_date': '2027-01-31'}
                                        for stage, amount in zip(('signed_sow', 'uat', 'completion'), amounts)]}

        agreed = '18711000.00'
        good = bill(cov, 'signed_sow', None, None, values(agreed, ['5613300.00', '7484400.00', '5613300.00']), [], agreed)
        self.assertEqual((good['status'], good['total']), ('prepared', '5613300.00'))
        before = bill(cov, 'signed_sow', None, None,
                      values('20790000.00', ['6237000.00', '8316000.00', '6237000.00']), [], agreed)
        self.assertEqual(before['status'], 'held')
        self.assertIn('Contract value must be the agreed total after the client discount (18711000.00)', before['findings'])
        self.assertTrue(any(f.startswith('Stage amounts add up to 20790000.00') for f in before['findings']))
        # Without a client discount nothing changes.
        plain = bill(cov, 'signed_sow', None, None, values('20790000.00', ['6237000.00', '8316000.00', '6237000.00']), [])
        self.assertEqual(plain['status'], 'prepared')


class ProposalDiscountApiTests(TestCase):
    def test_panel_shows_figures_and_records_and_approves_through_the_api(self):
        f = setup(costing={'values': rate_card_values(), 'extra': (('ceo', 'CEO'),)})
        w = f['work']
        factory.run_until_wait(w.pk)
        url = f'/api/v1/work/{w.pk}/proposal-discount'
        self.client.force_login(f['actor'])
        item = self.client.get(f'/api/v1/work/{w.pk}').json()
        self.assertIn('proposal-discount', [panel['key'] for panel in item['panels']])
        read = self.client.get(url)
        self.assertEqual(read.status_code, 200, read.content)
        read = read.json()
        self.assertTrue(read['can_record'])
        self.assertEqual((read['standard']['price_before'], read['standard']['label']), ('20790000.00', 'healthy'))
        self.assertIsNone(read['discount'])
        body = {'action': 'record', 'expected_revision': read['expected_revision'], 'case_revision': read['case_revision'],
                'proposal_id': read['proposal_id'], 'kind': 'percent', 'value': '10', 'reason': 'Client email of 4 Dec',
                'upload_ids': [upload(f)], 'operation_key': str(uuid.uuid4()), 'predecessor_id': None}
        sent = self.client.post(url, body, content_type='application/json')
        self.assertEqual(sent.status_code, 201, sent.content)
        read = self.client.get(url).json()
        self.assertEqual(read['discount']['figures']['price_after'], '18711000.00')
        self.assertEqual((read['discount']['figures']['margin_percent'], read['discount']['figures']['label']),
                         ('8.00', 'below_floor'))
        self.assertEqual(read['discount']['files'], [{'name': 'client-request.pdf'}])
        self.assertEqual(read['below_floor']['status'], 'waiting')
        self.assertFalse(read['below_floor']['can_approve'])   # the recorder
        self.assertIn('Below floor', read['hold'])

        self.client.force_login(f['ceo'])
        read = self.client.get(url).json()
        self.assertTrue(read['below_floor']['can_approve'])
        self.assertFalse(read['can_record'])
        refused = self.client.post(url, {**body, 'expected_revision': read['expected_revision'],
                                         'case_revision': read['case_revision'], 'operation_key': str(uuid.uuid4()),
                                         'predecessor_id': read['discount']['id']}, content_type='application/json')
        self.assertEqual(refused.status_code, 403, refused.content)
        read = self.client.get(url).json()
        approve = {'action': 'approve_below_floor', 'expected_revision': read['expected_revision'],
                   'case_revision': read['case_revision'], 'discount_id': read['discount']['id'],
                   'note': 'Approved for a strategic client'}
        sent = self.client.post(url, approve, content_type='application/json')
        self.assertEqual(sent.status_code, 201, sent.content)
        read = self.client.get(url).json()
        self.assertEqual(read['below_floor']['status'], 'approved')
        self.assertIsNone(read['hold'])
