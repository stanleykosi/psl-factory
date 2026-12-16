from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.models import Case, Evidence
from apps.documents import controlled
from apps.documents.models import Publication, Version
from apps.pmo import commercial
from apps.pmo.models import CommercialDocumentBinding
from apps.workflows.models import HumanTask
from tests.helpers import rev
from tests.railway_sow_review_seed import CORRECTED, ORIGINAL, TRIAL, prepare, proposal


class StandaloneSOWReviewTests(TestCase):
    def setUp(self):
        self.trial = get_user_model().objects.create_user(TRIAL)

    def review(self, prepared, case, verb, note):
        return controlled.review_version(self.trial, case.pk, prepared['version'], verb, note, rev(case))

    def test_trial_compares_and_approves_exact_statement_without_delivery(self):
        self.assertEqual(connection.vendor, 'postgresql')
        prepared = prepare('approve')
        case = Case.objects.get(pk=prepared['case'])
        self.assertEqual(prepared['task_status'], 'open')
        before = Version.objects.get(pk=prepared['original'])
        current = Version.objects.get(pk=prepared['version'])
        self.assertEqual(current.number, 2)
        self.assertEqual(before.template_id, current.template_id)
        self.assertEqual(before.commercialdocumentbinding.revision.sources['costing'],
                         current.commercialdocumentbinding.revision.sources['costing'])
        self.assertIn(ORIGINAL, str(before.payload))
        self.assertIn(CORRECTED, str(current.payload))
        self.assertIn('SAMPLE original wording needs the handover detail', before.reviews.get().note)
        with self.assertRaises(ValidationError):
            self.review(prepared, case, 'publish', 'Cannot publish through review')
        self.assertFalse(Publication.objects.filter(version__document__case=case).exists())
        approved = self.review(prepared, case, 'approve', 'SAMPLE exact version checked')
        self.assertEqual(current.reviews.get().note, approved.note)
        confirmed = prepare('approve')
        self.assertEqual(confirmed['task_status'], 'completed')
        self.assertTrue(confirmed['preserved'])
        self.assertFalse(Publication.objects.filter(version__document__case=case).exists())

    def test_return_proof_survives_a_corrected_source_version_and_fresh_review(self):
        prepared = prepare('return')
        case = Case.objects.get(pk=prepared['case'])
        returned = self.review(prepared, case, 'return', 'SAMPLE check the exact checklist label')
        self.assertEqual(returned.verdict, 'return')
        other = prepare('approve')
        with self.assertRaises(ValidationError):
            self.review(other, case, 'approve', 'Wrong workspace')
        owner = get_user_model().objects.get(pk=prepared['preparer'])
        original = CommercialDocumentBinding.objects.get(version_id=prepared['version'])
        proof = {kind: Evidence.objects.get(pk=ref, case=case) for kind, ref in original.revision.sources.items()}
        revised = 'SAMPLE: deliver for the same clinic and include the signed-off printed handover checklist.'
        candidate = proposal(owner, case, proof, revised)
        def revise(actor):
            return commercial.draft_submission(actor, case.pk, candidate.pk, prepared['template'], rev(case),
                template_scope_id=prepared['scope'], replaces_version_id=prepared['version'])

        with self.assertRaises(PermissionDenied):
            revise(self.trial)
        successor = revise(owner)
        self.assertEqual(successor.number, 3)
        self.assertFalse(successor.reviews.exists())
        self.assertFalse(HumanTask.objects.filter(version=successor).exists())
        task = controlled.request_review(owner, case.pk, successor.pk, rev(case))
        self.assertEqual((task.status, task.required_role), ('open', 'PMO Lead'))
        self.assertIn(CORRECTED, str(original.version.payload))
        self.assertIn(revised, str(successor.payload))
        self.assertEqual(original.version.reviews.get().note, 'SAMPLE check the exact checklist label')
        self.assertFalse(Publication.objects.filter(version__document__case=case).exists())
