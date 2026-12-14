"""Role-separated asset period Return, revised evidence and exact schedule verification."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from apps.core.services import add_evidence

from apps.core.models import Case, Evidence
from apps.finance import ppe
from apps.identity import staff
from apps.identity.models import Grant
from apps.workflows import factory, factory_ppe as flow
from apps.workflows.models import FactoryWork
from tests import railway_admitted_ppe_date_seed as seed, railway_admitted_schedule_seed as admission_seed
from tests.helpers import rev
from tests.railway_batch_walkthrough_seed import PREVIEW_PROJECT
from tests.test_staff_profiles import configured


ENVIRONMENT = {'RAILWAY_PROJECT_ID': PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
               'PSL_COMPOSED_WALKTHROUGH': '1', seed.GUARD: '1'}


@patch.dict('os.environ', ENVIRONMENT)
@patch.object(admission_seed, 'ADMISSION_TENANT', 'staff-accounts')
@patch.object(admission_seed, 'ADMISSION_PROFILE', 'sample-reader')
class AdmittedPPEDateWalkthroughTests(TestCase):
    def test_return_requires_distinct_period_explanation_before_fresh_schedule_review(self):
        configuration = configured()
        origin = configuration['scopes'][0]['case']
        reviewer = get_user_model().objects.create_user('psl-agent-trial')
        invitation, token = staff.invite(configuration['actor'], origin.pk, 'sample-invited-asset-dates',
                                         'Sample asset dates preparer', 'sample-asset-dates@example.invalid',
                                         ['case.read'], rev(origin), profile_key='sample-reader')
        maker = staff.accept(token, 'Synthetic!sample.asset.dates.385')
        source_grants = Grant.objects.filter(user__in=[maker, reviewer])
        before = set(source_grants.values_list('case_id', 'user_id', 'action', 'active'))
        with patch.dict('os.environ', {seed.GUARD: '0'}), self.assertRaises(RuntimeError):
            seed.prepare(invitation.pk, maker.pk)
        self.assertFalse(Case.objects.filter(tenant=seed.TENANT).exists())
        sample = seed.prepare(invitation.pk, maker.pk)
        self.assertEqual(seed.prepare(invitation.pk, maker.pk), sample)
        case = Case.objects.get(pk=sample['case'], tenant=seed.TENANT, synthetic=True)
        self.assertEqual(set(source_grants.exclude(case=case).values_list('case_id', 'user_id', 'action', 'active')),
                         before)
        self.assertEqual(set(source_grants.filter(case=case, user=reviewer).values_list('action', flat=True)),
                         set(seed.REVIEWER_ACTIONS))
        register = ppe.exact(case, sample['register'], 'ppe_register')
        self.assertEqual((register.actor_id, register.evidence_id), (maker.pk, sample['original']))
        self.assertTrue(register.result['date_basis_ambiguous'])
        self.assertFalse(register.reviews.exists())
        self.assertFalse(FactoryWork.objects.filter(case=case).exists())

        self.client.force_login(maker)
        started = self.client.post(sample['start_path'], {
            'line': flow.DEFINITION, 'case_id': str(case.pk), 'case_revision': rev(case),
            'idempotency_key': 'sample-asset-dates-start', 'background': True,
            'intake': {'register_id': register.pk, 'prior_id': None, 'ledger_id': sample['mapping']},
        }, content_type='application/json')
        self.assertEqual(started.status_code, 200, started.content)
        work = FactoryWork.objects.get(pk=started.json()['work_id'], case=case, actor=maker, definition=flow.DEFINITION)
        decision = f'/api/v1/work/{work.pk}/reviews'
        detail = f'/api/v1/work/{work.pk}/assets'
        factory.run_until_wait(work.pk)

        def decide(target, purpose, verdict, evidence, note):
            work.refresh_from_db()
            return self.client.post(decision, {'kind': 'asset', 'target_id': target.pk, 'purpose': purpose,
                'verdict': verdict, 'evidence_id': evidence, 'note': note, 'expected_revision': work.revision,
                'case_revision': rev(case)}, content_type='application/json')

        self.assertEqual(self.client.get(detail).json()['review_options'], [])
        denied = decide(register, 'basis', 'approve', sample['initial_basis'], 'Wrong role for dates.')
        self.assertEqual(denied.status_code, 403)
        self.assertFalse(register.reviews.exists())

        self.client.force_login(reviewer)
        self.assertEqual(decide(register, 'register', 'approve', sample['review_evidence'],
                                   'The supplied synthetic register is in scope. Review the dates separately.').status_code, 200)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(flow.report(work, reviewer)['stage'], 'basis_review')
        self.assertIsNone(flow.schedule(work))
        self.assertIn('basis', [row['purpose'] for row in self.client.get(detail).json()['review_options']])
        returned_reason = 'Explain the difference between the printed label and the reporting period.'
        self.assertEqual(decide(register, 'basis', 'return', sample['initial_basis'], returned_reason).status_code, 200)
        returned = ppe.latest(register, 'basis')
        self.assertEqual((returned.verdict, returned.actor_id, returned.note), ('return', reviewer.pk, returned_reason))
        basis = self.client.get(detail).json()
        self.assertEqual(basis['stage'], 'basis_review')
        self.assertIsNone(basis['schedule'])
        self.assertIn('basis', [option['purpose'] for option in basis['review_options']])
        self.assertIsNone(flow.schedule(work))

        unchanged = decide(register, 'basis', 'approve', sample['initial_basis'], 'Attempt to reuse the first proof.')
        self.assertContains(unchanged, 'Record corrected asset evidence before a fresh Finance decision', status_code=422)
        self.assertEqual(ppe.latest(register, 'basis').pk, returned.pk)
        self.assertIsNone(flow.schedule(work))

        self.client.force_login(maker)
        self.assertEqual(self.client.get(detail).json()['review_options'], [])
        add_evidence(maker, case.pk, 'ppe_basis_explanation', seed.corrected_explanation(sample),
                     seed.CORRECTED_SOURCE, rev(case))
        fresh = Evidence.objects.get(case=case, kind='ppe_basis_explanation', source=seed.CORRECTED_SOURCE,
                                     created_by=maker)
        self.assertGreater(fresh.version, returned.evidence.version)
        self.assertNotEqual(fresh.sha256, returned.evidence.sha256)

        self.client.force_login(reviewer)
        self.assertEqual(decide(register, 'basis', 'approve', fresh.pk,
                                   'The corrected explanation reconciles the reporting period and printed label.').status_code, 200)
        confirmed = ppe.latest(register, 'basis')
        self.assertEqual((confirmed.evidence_id, confirmed.verdict, confirmed.actor_id), (fresh.pk, 'approve', reviewer.pk))
        self.assertTrue(register.reviews.filter(pk=returned.pk, verdict='return').exists())
        factory.run_until_wait(work.pk)
        schedule = flow.schedule(work)
        self.assertIsNotNone(schedule)
        self.assertEqual(schedule.snapshot['basis_review'], confirmed.pk)
        self.assertEqual(schedule.result['status'], 'ready')
        for field, key in [('label_as_of', 'label'), ('period_start', 'period_start'), ('period_end', 'period_end')]:
            self.assertEqual(schedule.result['scope'][field], sample[key])
        work.refresh_from_db()
        self.assertEqual(flow.report(work, reviewer)['stage'], 'output_review')

        self.assertEqual(decide(schedule, 'schedule', 'approve', sample['review_evidence'],
                                   'Finance reviewed the schedule against the corrected reporting basis.').status_code, 200)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        verification = flow.verify(work, reviewer)
        self.assertEqual((verification['register'], verification['schedule'], verification['ledger']),
                         (register.pk, schedule.pk, sample['mapping']))
        self.assertFalse(verification['ledger_posted'])
        self.assertEqual(verification['full_owner_oracle_acceptance'], 'unresolved')
        final = self.client.get(detail).json()
        self.assertEqual((final['stage'], final['accounting_note_id']), ('complete', sample['mapping']))
        self.assertIsNotNone(final['schedule'])
        self.assertEqual(seed.prepare(invitation.pk, maker.pk)['existing_work'], work.pk)
