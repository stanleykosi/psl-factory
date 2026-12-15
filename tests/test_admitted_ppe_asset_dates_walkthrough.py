"""Synthetic dates from typed intake through owner-separated configuration and final review."""

from django.core.exceptions import PermissionDenied
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from apps.core.services import add_evidence
from apps.policy.ppe_drafts import draft_ppe_policy
from django.utils import timezone

from apps.core.models import Case, Evidence
from apps.finance import ppe, ppe_dates
from apps.finance.models import ScheduleWork
from apps.identity import staff
from apps.identity.models import Grant
from apps.policy.models import Configuration
from apps.policy.services import resolve, transition
from apps.workflows import factory, factory_ppe as flow
from apps.workflows.models import FactoryWork
from tests import railway_admitted_ppe_asset_dates_seed as seed, railway_admitted_schedule_seed as admission_seed
from tests.helpers import rev
from tests.railway_batch_walkthrough_seed import PREVIEW_PROJECT
from tests.test_staff_profiles import configured


ENVIRONMENT = {'RAILWAY_PROJECT_ID': PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
               'PSL_COMPOSED_WALKTHROUGH': '1', seed.GUARD: '1'}


@patch.dict('os.environ', ENVIRONMENT)
@patch.object(admission_seed, 'ADMISSION_TENANT', 'staff-accounts')
@patch.object(admission_seed, 'ADMISSION_PROFILE', 'sample-reader')
class AdmittedPPEAssetDatesWalkthroughTests(TestCase):
    def test_unknown_date_and_rule_holds_end_only_after_exact_review_and_activation(self):
        initial = configured()
        origin = initial['scopes'][0]['case']
        reviewer = get_user_model().objects.create_user('psl-agent-trial')
        invitation, token = staff.invite(initial['actor'], origin.pk, 'sample-admitted-individual-asset-dates',
                                         'Sample asset dates preparer', 'sample-asset-dates@example.invalid',
                                         ['case.read'], rev(origin), profile_key='sample-reader')
        maker = staff.accept(token, 'Synthetic!asset.date.demo.974')
        grants = Grant.objects.filter(user__in=[maker, reviewer])
        before = set(grants.values_list('case_id', 'user_id', 'action', 'active'))
        with patch.dict('os.environ', {seed.GUARD: '0'}), self.assertRaises(RuntimeError):
            seed.prepare(invitation.pk, maker.pk)
        self.assertFalse(Case.objects.filter(tenant=seed.TENANT).exists())
        sample = seed.prepare(invitation.pk, maker.pk)
        self.assertEqual(seed.prepare(invitation.pk, maker.pk), sample)
        case = Case.objects.get(pk=sample['case'], tenant=seed.TENANT, synthetic=True)
        self.assertEqual(set(grants.exclude(case=case).values_list('case_id', 'user_id', 'action', 'active')), before)
        self.assertEqual(set(grants.filter(case=case, user=maker).values_list('action', flat=True)), set(seed.MAKER_ACTIONS))
        self.assertEqual(set(grants.filter(case=case, user=reviewer).values_list('action', flat=True)),
                         set(seed.REVIEWER_ACTIONS))
        self.assertFalse(FactoryWork.objects.filter(case=case).exists())
        self.assertFalse(Evidence.objects.filter(case=case, kind=ppe_dates.FACT_KIND).exists())
        self.assertEqual(resolve(ppe_dates.COMPONENT, case).status, 'MISSING')
        original = ppe.exact(case, sample['register'], 'ppe_register')
        self.assertFalse(original.reviews.exists())
        ppe.review(reviewer, case.pk, original.pk, 'register', 'approve', sample['review_evidence'],
                   'The original supplied-fraction register is in scope.', rev(case))
        ordinary = ppe.prepare(maker, case.pk, 'sample-supplied-fraction-baseline', original.pk, None,
                               sample['mapping'], rev(case))
        # an asset with no in-service date has no charge until a date is recorded (15 Dec 2026)
        self.assertEqual((ordinary.result['status'], ordinary.result['rows'][0]['charge']), ('held', None))
        self.assertIn('in_service_date_unknown', ordinary.result['rows'][0]['findings'])
        self.assertNotIn(ppe_dates.COMPONENT, ordinary.snapshot['policies'])

        def record(register, date, proof):
            self.client.force_login(maker)
            posted = self.client.post(f"{sample['asset_path']}/{register.pk}/dates", {
                'asset_id': sample['asset'], 'delivery_date': sample['delivery_date'], 'in_service_date': date,
                'fraction_basis': ppe_dates.DERIVED, 'evidence_id': proof, 'case_revision': rev(case)})
            self.assertEqual(posted.status_code, 201, posted.content)
            return ScheduleWork.objects.get(case=case, kind='ppe_register', reference=original.reference,
                                            version=register.version + 1)

        unknown = record(original, '', sample['missing_support'])
        started = self.client.post(sample['start_path'], {
            'line': flow.DEFINITION, 'case_id': str(case.pk), 'case_revision': rev(case),
            'idempotency_key': 'individual-asset-dates', 'background': True,
            'intake': {'register_id': unknown.pk, 'prior_id': None, 'ledger_id': sample['mapping']},
        }, content_type='application/json')
        self.assertEqual(started.status_code, 200, started.content)
        work = FactoryWork.objects.get(pk=started.json()['work_id'], case=case, actor=maker, definition=flow.DEFINITION)
        decision = f'/api/v1/work/{work.pk}/reviews'
        detail = f'/api/v1/work/{work.pk}/assets'

        def approve(target, purpose, evidence_id):
            work.refresh_from_db()
            response = self.client.post(decision, {'kind': 'asset', 'target_id': target.pk, 'purpose': purpose,
                'verdict': 'approve', 'evidence_id': evidence_id, 'note': 'Independent review of the exact synthetic source.',
                'expected_revision': work.revision, 'case_revision': rev(case)}, content_type='application/json')
            self.assertEqual(response.status_code, 200, response.content)

        def rebuild(register):
            self.client.force_login(maker)
            work.refresh_from_db()
            flow.correct(maker, work.pk, work.revision, rev(case), register.pk, None, sample['mapping'],
                         'Use the exact current supplied dates and reviewed rule.')

        self.client.force_login(reviewer)
        approve(unknown, 'register', sample['review_evidence'])
        self.assertIsNone(flow.schedule(work))
        approve(unknown, 'basis', sample['basis_evidence'])
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        held_unknown = flow.schedule(work)
        self.assertIn('in_service_date_unknown', held_unknown.result['rows'][0]['findings'])
        self.assertIsNone(held_unknown.result['rows'][0]['charge'])
        self.assertIsNone(self.client.get(detail).json()['schedule'])

        add_evidence(reviewer, case.pk, 'finance_oracle', seed.oracle_body(sample), seed.ORACLE_SOURCE, rev(case))
        oracle = Evidence.objects.get(case=case, kind='finance_oracle', source=seed.ORACLE_SOURCE, created_by=reviewer)
        dated = record(unknown, sample['in_service_date'], sample['supplied_support'])
        rebuild(dated)
        self.assertEqual(self.client.get(detail).json()['review_options'], [])
        draft_ppe_policy(maker, case.pk, ppe_dates.COMPONENT, seed.configuration(sample, oracle.pk),
                         sample['policy_evidence'], timezone.now())
        rule = Configuration.objects.get(case=case, component=ppe_dates.COMPONENT)
        transition(maker, rule.pk, 'validated')
        with self.assertRaises(PermissionDenied):
            transition(maker, rule.pk, 'active')
        self.assertEqual(rule.states.order_by('-pk').first().state, 'validated')

        self.client.force_login(reviewer)
        approve(dated, 'register', sample['review_evidence'])
        approve(dated, 'basis', sample['basis_evidence'])
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        held_rule = flow.schedule(work)
        self.assertIn('in_service_fraction_rule_required', held_rule.result['rows'][0]['findings'])
        self.assertIsNone(held_rule.result['rows'][0]['charge'])
        self.assertIsNone(self.client.get(detail).json()['schedule'])
        transition(reviewer, rule.pk, 'active')
        self.assertEqual(rule.states.order_by('-pk').first().actor_id, reviewer.pk)

        rebuild(dated)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        calculated = flow.schedule(work)
        self.assertEqual(calculated.result['status'], 'ready')
        self.assertEqual(calculated.result['rows'][0]['charge'], '100.00')
        self.assertEqual(calculated.result['rows'][0]['used_fraction'], '1')
        self.assertEqual(calculated.snapshot['policies'][ppe_dates.COMPONENT]['id'], rule.pk)
        self.assertEqual(flow.report(work, maker)['stage'], 'output_review')

        self.client.force_login(reviewer)
        approve(calculated, 'schedule', sample['review_evidence'])
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        self.assertEqual(flow.verify(work, reviewer)['ledger'], sample['mapping'])
        self.assertFalse(flow.verify(work, reviewer)['ledger_posted'])
        final = self.client.get(detail).json()
        self.assertEqual((final['stage'], final['accounting_note_id']), ('complete', sample['mapping']))
        self.assertIsNotNone(final['schedule'])
        for historical in (held_unknown, held_rule):
            self.assertEqual(ScheduleWork.objects.get(pk=historical.pk).result['status'], 'held')
        self.assertEqual(seed.prepare(invitation.pk, maker.pk)['existing_work'], work.pk)
