from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

from apps.core.models import Case, Evidence
from apps.documents.models import Publication
from apps.identity import staff
from apps.identity.models import Grant
from apps.pmo.models import RFPDocumentBinding, RFPSubmission, RFPSubmissionPack
from apps.policy.services import active_component, reference_values
from apps.workflows import factory
from apps.workflows.models import FactoryWork, HumanTask
from tests import railway_admitted_schedule_seed as admission_seed
from tests import railway_rfp_submission_pack_seed as seed
from tests.helpers import rev
from tests.test_staff_profiles import configured


@patch.object(admission_seed, 'ADMISSION_TENANT', 'staff-accounts')
@patch.object(admission_seed, 'ADMISSION_PROFILE', 'sample-reader')
class RFPSubmissionPackFixtureTests(TestCase):
    def test_exact_admission_and_review_role_start_before_the_first_pack(self):
        self.assertEqual(connection.vendor, 'postgresql')
        data = configured()
        origin = data['scopes'][0]['case']
        trial = get_user_model().objects.create_user(seed.TRIAL)
        invitation, token = staff.invite(data['actor'], origin.pk, 'sample-admitted-pack-maker',
            'Sample independent pack preparer', 'sample-pack-maker@example.invalid', ['case.read'],
            rev(origin), profile_key='sample-reader')
        maker = staff.accept(token, 'Synthetic!pack-maker.1247')
        native_grants = set(Grant.objects.filter(user=maker).values_list('case_id', 'action', 'active'))
        with self.assertRaisesMessage(RuntimeError, 'No exact matching accepted synthetic invitation'):
            seed.prepare(invitation.pk + 1000, maker.pk)
        self.assertFalse(Case.objects.filter(pk=seed.CASE_ID).exists())

        sample = seed.prepare(invitation.pk, maker.pk)
        case = Case.objects.get(pk=sample['case'])
        self.assertNotEqual(case.pk, origin.pk)
        self.assertEqual((sample['maker'], sample['reviewer']), (maker.pk, trial.pk))
        self.assertIsNone(sample['current_controlled_version'])
        self.assertFalse(RFPSubmissionPack.objects.filter(response__rfp__case=case).exists())
        self.assertFalse(RFPDocumentBinding.objects.filter(response__rfp__case=case).exists())
        received = Evidence.objects.get(case=case, pk=sample['received'])
        self.assertEqual(received.body, seed.FILE_REQUIREMENT)
        execution = reference_values(active_component(seed.COMPONENT, case))[0]
        self.assertIsNone(execution['executor_id'])
        self.assertFalse(Grant.objects.filter(case=case, action='document.publish').exists())
        self.assertEqual(set(Grant.objects.filter(user=maker).exclude(case=case)
                             .values_list('case_id', 'action', 'active')), native_grants)

        from tests import current_factory_checks as api
        work = FactoryWork.objects.get(case=case, pk=sample['work'])
        route = f'work/{work.pk}/bid-pack'
        pack = {**api.versions(work), 'response_id': sample['response'], 'base_pack_id': None,
                'cover_note': seed.COVER_NOTE, 'file_extension': sample['file_extension'],
                'file_count': sample['file_count'], 'file_size_rule': sample['file_size_rule'],
                'file_size_bytes': sample['file_size_bytes']}
        self.client.force_login(trial)
        api.send(self, route, pack, status=403)
        self.client.force_login(maker)
        api.send(self, route, pack)

        factory.run_until_wait(work.pk)
        binding = RFPDocumentBinding.objects.get(response_id=sample['response'])
        self.assertFalse(HumanTask.objects.filter(version=binding.version).exists())
        work.refresh_from_db()
        self.assertEqual(api.read(self, route)['document_version_id'], binding.version_id)
        api.send(self, route + '/review-request', {
            **api.versions(work), 'pack_id': binding.snapshot['submission_pack'], 'version_id': binding.version_id,
        })
        self.assertTrue(HumanTask.objects.filter(version=binding.version, status='open').exists())
        self.assertFalse(any(x['kind'] == 'document' for x in api.row(maker, work)['rfp']['decisions']))
        self.client.force_login(trial)
        review = api.read(self, route)
        self.assertTrue(any(x['kind'] == 'document' for x in api.row(trial, work)['rfp']['decisions']))
        self.assertEqual(review['cover_note'], seed.COVER_NOTE)
        self.assertEqual(review['document_version_id'], binding.version_id)
        self.assertEqual(seed.prepare(invitation.pk, maker.pk)['current_controlled_version'], binding.version_id)
        self.assertFalse(Publication.objects.filter(version__document__case=case).exists())
        self.assertFalse(RFPSubmission.objects.filter(response__rfp__case=case).exists())
