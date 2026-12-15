from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase

from apps.core.models import Audit, Case
from apps.finance import payroll_departure as timing, payroll_identity as names
from apps.finance.hrfinance_models import HRReadSnapshot
from apps.finance.payroll_models import PayrollHRFollowup, PayrollInput, PayrollPublication, PayrollRun
from apps.identity import staff
from apps.identity.models import Grant
from tests import railway_admitted_payroll_seed as seed, railway_admitted_schedule_seed as admission_seed
from tests import current_factory_checks as api
from tests.helpers import rev
from tests.railway_batch_walkthrough_seed import PREVIEW_PROJECT
from tests.test_staff_profiles import configured


@patch.dict('os.environ', {'RAILWAY_PROJECT_ID': PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
                         'PSL_COMPOSED_WALKTHROUGH': '1', seed.GUARD: '1'})
@patch.object(admission_seed, 'ADMISSION_TENANT', 'staff-accounts')
@patch.object(admission_seed, 'ADMISSION_PROFILE', 'sample-reader')
class AdmittedPayrollWalkthroughTests(TestCase):
    def test_only_the_exact_admitted_people_can_complete_the_two_private_source_checks(self):
        data = configured()
        origin = data['scopes'][0]['case']
        users = get_user_model().objects
        hr_actor = users.create_user('psl-agent-trial')
        invitation, token = staff.invite(data['actor'], origin.pk, 'sample-payroll-preparer', 'Sample payroll preparer',
            'sample-payroll-preparer@example.invalid', ['case.read'], rev(origin), profile_key='sample-reader')
        maker = staff.accept(token, 'Synthetic!payroll.fixture.471')
        grants = Grant.objects.filter(user__in=(maker, hr_actor))
        original_grants = set(grants.values_list('user_id', 'case_id', 'action', 'active'))
        with patch.dict('os.environ', {seed.GUARD: '0'}), self.assertRaises(RuntimeError):
            seed.prepare(invitation.pk, maker.pk)
        with self.assertRaises(RuntimeError):
            seed.prepare(invitation.pk, hr_actor.pk)
        origin_access = grants.filter(case=origin, user=maker, action='case.read')
        origin_access.update(active=False)
        try:
            with self.assertRaises(PermissionDenied):
                seed.prepare(invitation.pk, maker.pk)
        finally:
            origin_access.update(active=True)
        self.assertFalse(Case.objects.filter(tenant=seed.TENANT).exists())

        sample = seed.prepare(invitation.pk, maker.pk)
        case = Case.objects.get(pk=sample['case'], synthetic=True)
        self.assertEqual(seed.prepare(invitation.pk, maker.pk), dict(sample, preserved=True))
        self.assertEqual(set(grants.exclude(case=case).values_list('user_id', 'case_id', 'action', 'active')),
                         original_grants)
        self.assertEqual(set(grants.filter(case=case, active=True).values_list('user_id', 'action')),
                         {(maker.pk, action) for action in seed.MAKER_ACTIONS}
                         | {(hr_actor.pk, action) for action in seed.HR_ACTIONS})
        self.assertTrue(PayrollInput.objects.filter(pk=sample['input'], actor=maker, request__case=case).exists())
        self.assertTrue(HRReadSnapshot.objects.filter(pk=sample['hr_snapshot'], actor=hr_actor,
                                                     contract__need__case=case).exists())
        self.assertTrue(PayrollRun.objects.filter(pk=sample['match'], kind='match', request__case=case,
                                                 reviews__verdict='approve').exists())
        self.assertFalse(Audit.objects.filter(case=case, action__in=(names.FACT, names.CHECK, timing.FACT, timing.CHECK)).exists())

        base = f'projects/{case.pk}/payroll'
        checks = base + '/name-checks'
        payroll_name, hr_name = 'Fictional Avery East', 'Fictional Avery West'
        episode = 'sample-employment-period'
        departed = '2026-09-30T17:00:00+01:00'
        settled = '2026-10-02T15:00:00+01:00'

        def attest_name(side, record, row, name, status=201):
            api.send(self, base + '/name-attestations', {
                'side': side, 'record_id': record, 'row_key': row, 'name': name,
                'source_reference': 'Fictional owner name record', 'revision': rev(case),
            }, status=status)

        self.client.force_login(maker)
        self.assertEqual(api.read(self, checks)['attestation_sides'], ['payroll'])
        attest_name('hr', sample['hr_snapshot'], sample['staff'], hr_name, status=403)
        attest_name('payroll', sample['input'], sample['row'], payroll_name)
        payment = timing.capture(maker, case.pk, 'settlement', episode, 'settled', settled,
                                 'sample-payroll-settlement', 'v1', rev(case),
                                 input_id=sample['input'], row=sample['row'])

        self.client.force_login(hr_actor)
        self.assertEqual(api.read(self, checks)['attestation_sides'], ['hr'])
        attest_name('hr', sample['hr_snapshot'], sample['staff'], hr_name)
        timing.capture(hr_actor, case.pk, 'employment', episode, 'ended', departed,
                       'sample-hr-departure', 'v1', rev(case), employee=sample['staff'])

        self.client.force_login(maker)
        checked = api.send(self, checks, {'revision': rev(case), 'run_id': sample['match'],
                                          'input_id': sample['input'], 'row_key': sample['row']}, status=201)
        self.assertEqual(checked['result'], 'different')
        self.assertNotIn(payroll_name, str(checked))
        self.assertNotIn(hr_name, str(checked))
        detail = f"{checks}/{checked['id']}"
        routed = api.send(self, detail, {'revision': rev(case)})
        self.assertEqual(api.read(self, detail)['followup'], routed['followup_id'])
        self.assertTrue(PayrollHRFollowup.objects.filter(pk=routed['followup_id'], run_id=sample['match'],
                                                        record__snapshot_id=sample['hr_snapshot']).exists())
        finding = timing.check(maker, case.pk, payment.pk, rev(case))
        observed = timing.readback(maker, case.pk, finding.pk)
        self.assertEqual(observed['result'], 'after')
        self.assertFalse(observed['can_acknowledge'])
        self.assertTrue(timing.readback(hr_actor, case.pk, finding.pk)['can_acknowledge'])
        timing.acknowledge(hr_actor, case.pk, finding.pk, rev(case))
        acknowledged = timing.readback(hr_actor, case.pk, finding.pk)
        self.assertTrue(acknowledged['acknowledged'])
        self.assertNotIn(departed, str(acknowledged))
        self.assertNotIn(settled, str(acknowledged))

        aggregate = users.get(pk=sample['aggregate_reader'])
        self.client.force_login(aggregate)
        with self.assertRaises(PermissionDenied):
            timing.readback(aggregate, case.pk, finding.pk)
        api.read(self, detail, status=403)
        self.assertFalse(PayrollPublication.objects.filter(request__case=case).exists())
