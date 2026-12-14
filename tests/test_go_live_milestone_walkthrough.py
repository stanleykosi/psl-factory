"""Replay-preserving specimen for two separately authorised browser stations."""
import json
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

from apps.core.models import Audit, Case, Evidence
from apps.documents.models import Publication, PublicationJob, PublicationReceipt
from apps.finance.models import Handoff, InvoicePreparation
from apps.identity import staff
from apps.identity.models import Grant, StaffAdmission
from apps.pmo.models import Milestone
from apps.policy.models import Configuration
from apps.workflows import factory_go_live as go_live, factory_go_live_milestone as milestone
from apps.workflows.models import FactoryProgress, FactoryWork, Outbox
from apps.workflows.services import run_once
from tests import railway_admitted_schedule_seed as admission_seed
from tests import railway_go_live_milestone_walkthrough_seed as seed
from tests.helpers import rev
from tests.test_staff_profiles import configured


@patch.dict('os.environ', {'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance', 'RAILWAY_PROJECT_ID': seed.PREVIEW_PROJECT,
                           'PGDATABASE': 'synthetic-preview', seed.GUARD: '1'})
@patch.object(admission_seed, 'ADMISSION_TENANT', 'staff-accounts')
@patch.object(admission_seed, 'ADMISSION_PROFILE', 'sample-reader')
class GoLiveMilestoneWalkthroughSeedTests(TestCase):
    def test_exact_verified_sample_requires_settings_operator_then_admitted_pm_and_separate_proof(self):
        self.assertEqual(connection.vendor, 'postgresql')
        origin_fixture = configured()
        origin = origin_fixture['scopes'][0]['case']
        invitation, token = staff.invite(
            origin_fixture['actor'], origin.pk, seed.ADMITTED_USERNAME, 'Sample project manager',
            'sample-milestone-pm@example.invalid', ['case.read'], rev(origin), profile_key='sample-reader',
        )
        pm = staff.accept(token, 'Synthetic!milestone.sample.648')
        operator = get_user_model().objects.create_user('psl-agent-trial')
        origin_revision = rev(origin)
        origin_audits = list(Audit.objects.filter(case=origin).order_by('pk').values_list('pk', flat=True))
        admission = StaffAdmission.objects.get(invitation=invitation, user=pm)

        with patch.multiple(seed, ADMITTED_IDENTITY=(invitation.pk, pm.pk), ADMITTED_STAFF_CASE=origin.pk):
            with patch.dict('os.environ', {seed.GUARD: ''}):
                with self.assertRaisesMessage(RuntimeError, 'go-live milestone fixture guard'):
                    seed.run()
            self.assertFalse(Case.objects.filter(tenant=seed.TENANT).exists())
            stdout = StringIO()
            with redirect_stdout(stdout):
                seed.run()
        key, data = stdout.getvalue().strip().split('=', 1)
        self.assertEqual(key, seed.GUARD)
        sample = json.loads(data)
        self.assertFalse(sample['preserved'])
        self.assertEqual(seed.prepare(pm, operator, admission), sample | {'preserved': True})

        work = FactoryWork.objects.select_related('case').get(pk=sample['work'])
        case = work.case
        from apps.core.services import add_evidence
        from apps.policy.services import transition
        url = f'/api/v1/work/{work.pk}/go-live-replies'
        api = f'/api/v1/work/{work.pk}/go-live-milestone'
        self.assertNotEqual(case.pk, origin.pk)
        self.assertEqual(work.status, 'verified')
        self.assertEqual(go_live.verify(work)['acceptance'], sample['acceptance'])
        receipt = PublicationReceipt.objects.get(publication__factory_work=work)
        self.assertEqual(receipt.pk, sample['receipt'])
        self.assertEqual(receipt.publication.actor_id, sample['publisher'])
        self.assertEqual(receipt.recipient_id, sample['sponsor'])
        self.assertEqual(receipt.publication.version_id, sample['report'])
        self.assertEqual(receipt.publication.version.reviews.get().actor_id, operator.pk)
        self.assertEqual(PublicationJob.objects.get(publication=receipt.publication).status, 'confirmed')
        self.assertFalse(FactoryProgress.objects.filter(work=work).exists())
        self.assertFalse(Configuration.objects.filter(case=case, component=seed.COMPONENT).exists())
        self.assertFalse(Milestone.objects.filter(case=case).exists())
        self.assertFalse(Outbox.objects.filter(case=case).exists())
        self.assertFalse(Handoff.objects.filter(case=case).exists())

        mapping = {'action': 'draft_mapping', 'expected_revision': work.revision, 'case_revision': rev(case),
                   'name': sample['milestone_name'], 'owner_decision_id': sample['owner_decision']}
        self.client.force_login(pm)
        panel = self.client.get(url).json()['milestone']
        self.assertEqual(panel['owner_decision_ids'], [])
        self.assertIsNone(panel['configuration_id'])
        self.assertEqual(self.client.post(api, mapping, content_type='application/json').status_code, 403)
        self.client.force_login(operator)
        self.assertIn(sample['owner_decision'], self.client.get(url).json()['milestone']['owner_decision_ids'])
        drafted = self.client.post(api, {'action': 'draft_mapping', 'expected_revision': work.revision,
            'case_revision': rev(case), 'name': sample['milestone_name'], 'owner_decision_id': sample['owner_decision']},
            content_type='application/json')
        self.assertEqual(drafted.status_code, 201, drafted.content)
        configuration = Configuration.objects.get(case=case, component=seed.COMPONENT)
        self.assertEqual(configuration.states.latest('pk').state, 'draft')
        for action in ('validated', 'active'):
            transition(operator, configuration.pk, action)
        self.assertEqual(configuration.states.latest('pk').state, 'active')
        self.assertIsNone(self.client.get(url).json()['milestone']['configuration_id'])
        self.assertFalse(Milestone.objects.filter(case=case).exists())
        self.assertFalse(Grant.objects.filter(case=case, user=operator, action='milestone.complete', active=True).exists())

        self.client.force_login(pm)
        self.assertEqual(self.client.get(url).json()['milestone']['proof_ids'], [])
        add_evidence(pm, case.pk, 'completion',
                     'Fictional PM confirms the approved rollout milestone was reached. This is a separate record of completion.',
                     'synthetic:milestone-walkthrough-proof', rev(case))
        evidence = Evidence.objects.get(case=case, created_by=pm, kind='completion')
        self.assertEqual(self.client.get(url).json()['milestone']['proof_ids'], [evidence.pk])
        completion = self.client.post(api, {'action': 'record_completion', 'expected_revision': work.revision,
            'case_revision': rev(case), 'configuration_id': configuration.pk, 'acceptance_id': sample['acceptance'],
            'evidence_id': evidence.pk}, content_type='application/json')
        self.assertEqual(completion.status_code, 201, completion.content)
        self.assertEqual(self.client.get(url).json()['milestone']['recorded_id'], Milestone.objects.get(case=case).pk)
        recorded = Audit.objects.get(case=case, action=milestone.RECORDED)
        self.assertEqual(recorded.actor_id, pm.pk)
        self.assertEqual(recorded.data['receipt'], receipt.pk)
        self.assertEqual(recorded.data['evidence'], evidence.pk)
        self.assertEqual(Milestone.objects.get(case=case).completed_by_id, pm.pk)
        self.assertEqual(Outbox.objects.get(case=case).status, 'pending')
        self.assertFalse(Handoff.objects.filter(case=case).exists())
        self.assertTrue(run_once(case_id=case.pk))
        self.assertEqual(Handoff.objects.filter(case=case).count(), 1)
        self.assertFalse(InvoicePreparation.objects.filter(handoff__case=case).exists())
        self.assertEqual(Publication.objects.filter(factory_work=work).count(), 1)
        self.assertEqual(seed.prepare(pm, operator, admission), sample | {'preserved': True})
        self.assertEqual(rev(origin), origin_revision)
        self.assertEqual(list(Audit.objects.filter(case=origin).order_by('pk').values_list('pk', flat=True)), origin_audits)
