"""Both native closure gates honor the selected template's required review."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import TestCase

from apps.documents.controlled import request_review, review_version
from apps.identity.models import Grant
from apps.pmo import delivery_closure
from apps.pmo.delivery_documents import draft_delivery_document
from tests.helpers import rev
from tests.test_factory_closure import setup


class NativeClosureReviewGateTests(TestCase):
    def test_delivery_workbench_requires_current_exact_document_review(self):
        self.assertEqual(connection.vendor, 'postgresql')
        fixture = setup(review=True, capture=False)
        actor, case, dossier = fixture.actor, fixture.case, fixture.d
        inputs = {name: fixture.inputs[name] for name in ('retrospective_id', 'report_evidence_id')}

        def draft(data, previous=None):
            return draft_delivery_document(actor, case.pk, dossier.pk, 'closure', fixture.inputs['template_id'], data,
                                           rev(case), previous_version_id=previous)

        def approve_document(version):
            request_review(actor, case.pk, version.pk, rev(case))
            review_version(actor, case.pk, version.pk, 'approve', 'Reviewed this exact sample closure report.', rev(case))

        def approve_closure(version):
            return delivery_closure.decide_closure(actor, case.pk, version.pk, 'approve', fixture.e['requirements'].pk,
                'Head of PMO checked the exact sample closure packet.', rev(case))

        def finish():
            return delivery_closure.finalize_closure(actor, case.pk, dossier.pk, rev(case))

        original = draft(inputs)
        decisions = dossier.records.filter(kind='closure_decision')
        closures = dossier.records.filter(kind='closure')
        with self.assertRaisesMessage(ValidationError, 'approval of this exact outward projection is required'):
            approve_closure(original)
        self.assertFalse(decisions.exists())
        self.assertFalse(closures.exists())

        approve_document(original)
        approve_closure(original)
        prior = decisions.get()
        quality_grant = Grant.objects.filter(case=case, user=actor, action='document.review_controlled')
        self.assertEqual(quality_grant.update(active=False), 1)
        self.assertEqual(delivery_closure.closure_inputs(dossier, inputs), prior.snapshot)
        with self.assertRaises(PermissionDenied):
            approve_closure(original)
        with self.assertRaises(PermissionDenied):
            finish()
        self.assertFalse(closures.exists())
        self.assertEqual(decisions.get().pk, prior.pk)
        quality_grant.update(active=True)

        replacement_evidence = fixture.evidence('closure_report', 'A revised synthetic closure report with corrected lessons.')
        successor = draft(dict(inputs, report_evidence_id=replacement_evidence.pk), previous=original.pk)
        with self.assertRaisesMessage(ValidationError, 'A newer document revision is current'):
            approve_closure(original)
        with self.assertRaisesMessage(ValidationError, 'A newer document revision is current'):
            finish()
        with self.assertRaisesMessage(ValidationError, 'approval of this exact outward projection is required'):
            approve_closure(successor)
        self.assertFalse(closures.exists())

        approve_document(successor)
        approve_closure(successor)
        finish()
        self.assertEqual(closures.get().data['version_id'], successor.pk)
        self.assertEqual(decisions.count(), 2)
        self.assertTrue(decisions.filter(pk=prior.pk, data__version_id=original.pk).exists())
