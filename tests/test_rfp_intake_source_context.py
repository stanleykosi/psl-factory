from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.core.models import ClientContactRevision
from apps.core.services import add_evidence
from apps.documents.models import Publication
from apps.identity.models import Grant
from apps.pmo import rfp, rfp_intake_context, rfp_intake_upload
from apps.pmo.models import RFPCase, RFPIntake, RFPIntakeSourceContext, RFPSubmission
from apps.pmo.rfp_intake_context import SourceContext, validate
from apps.policy.models import Configuration
from tests.helpers import rev, setup_case
from tests.test_rfp_intake_upload import word_file


class RFPIntakeSourceContextTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor, cls.case = setup_case()
        cls.reader = get_user_model().objects.create_user(username='sample-rfp-context-reader')
        Grant.objects.bulk_create([Grant(case=cls.case, user=cls.reader, action=action)
                                   for action in ('case.read', 'rfp.read')])
        cls.source = add_evidence(cls.actor, cls.case.pk, 'rfp_intake',
            'SAMPLE Prospect named Sample Reconciliation. Submit to https://supplier.example.invalid/bids.',
            'synthetic:rfp-context-source')

    def setUp(self):
        self.client.force_login(self.actor)
        self.received_at = (timezone.now() - timedelta(minutes=2)).replace(microsecond=0)
        self.command = {'action': 'intake', 'revision': rev(self.case), 'reference': 'SAMPLE-RFP-SOURCE-CONTEXT',
            'received_at': self.received_at.isoformat(), 'deadline_status': 'unknown', 'note': 'Confirmed source receipt.'}
        self.context = {'prospect_name': 'Sample Reconciliation', 'submission_method': 'portal',
                        'submission_target': 'https://supplier.example.invalid/bids'}

    def record(self, *, attested=False, context=True, file=None, target=None):
        data = dict(self.context)
        if target:
            data['submission_target'] = target
        options = dict(source_context=SourceContext(**data) if context else None, context_attested=attested)
        args = (self.received_at, 'unknown', None, None, self.command['note'], self.command['revision'])
        if file:
            return rfp_intake_upload.record(self.actor, self.case.pk, self.command['reference'], *args, file, **options)
        return rfp.intake(self.actor, self.case.pk, self.command['reference'], self.source.pk, *args, **options)

    def current_intake(self):
        return RFPCase.objects.get(case=self.case).current_intake

    def test_attested_context_uses_exact_source_and_target_is_plain_text(self):
        self.assertEqual(connection.vendor, 'postgresql')
        with self.assertRaises(ValidationError):
            self.record()
        self.assertFalse(RFPCase.objects.filter(case=self.case).exists())
        self.record(attested=True)
        receipt = self.current_intake()
        self.assertEqual(receipt.evidence_id, self.source.pk)
        recorded = RFPIntakeSourceContext.objects.get(intake=receipt)
        self.assertEqual(recorded.submission_method, self.context['submission_method'])
        facts = rfp_intake_context.visible(self.actor, self.case, receipt)['facts']
        self.assertEqual(facts, SourceContext(**self.context))
        self.assertFalse(ClientContactRevision.objects.filter(case=self.case).exists())
        self.assertFalse(Configuration.objects.filter(case=self.case).exists())
        self.assertFalse(RFPSubmission.objects.filter(response__rfp=receipt.rfp).exists())
        self.assertFalse(Publication.objects.filter(version__document__case=self.case).exists())

    def test_source_and_reader_authority_are_checked_before_loading_observations(self):
        self.record(attested=True)
        receipt = self.current_intake()
        with CaptureQueriesContext(connection) as checks:
            with self.assertRaises(PermissionDenied):
                rfp_intake_context.visible(self.reader, self.case, receipt)
        self.assertFalse(any('"pmo_rfpintakesourcecontext"."submission_target"' in row['sql'] for row in checks))
        Grant.objects.create(case=self.case, user=self.reader, action='document.read')
        self.assertEqual(rfp_intake_context.visible(self.reader, self.case, receipt)['facts'], SourceContext(**self.context))
        Grant.objects.filter(case=self.case, user=self.actor, action='evidence.add').update(active=False)
        with CaptureQueriesContext(connection) as checks:
            with self.assertRaises(PermissionDenied):
                rfp_intake_context.visible(self.reader, self.case, receipt)
        self.assertFalse(any('"pmo_rfpintakesourcecontext"."submission_target"' in row['sql'] for row in checks))

    def test_same_uploaded_receipt_replays_only_with_the_same_source_facts(self):
        first_file = word_file()
        content = first_file.read()
        first_file.seek(0)
        from django.core.files.uploadedfile import SimpleUploadedFile
        def file():
            return SimpleUploadedFile(first_file.name, content)

        with patch('adapters.case_uploads.put') as put:
            self.record(file=first_file, attested=True)
            first = self.current_intake()
            self.record(file=file(), attested=True)
            with self.assertRaisesMessage(ValidationError, 'Stale revision'):
                self.record(file=file(), attested=True, target='Other portal')
            put.assert_called_once()
            page = self.client.get(f'/api/v1/received-bids/{self.case.pk}/receipts/{first.pk}')
            self.assertContains(page, self.context['submission_target'])
            self.assertEqual(page['Content-Type'].split(';')[0], 'application/json')
        self.assertEqual(RFPIntake.objects.filter(rfp__case=self.case).count(), 1)
        self.assertEqual(RFPIntakeSourceContext.objects.get(intake=first).submission_target, self.context['submission_target'])

    def test_legacy_unknown_and_db_constraints(self):
        self.record(context=False)
        legacy = self.current_intake()
        self.assertFalse(RFPIntakeSourceContext.objects.filter(intake=legacy).exists())
        self.assertIsNone(rfp_intake_context.visible(self.actor, self.case, legacy))
        for value in (SourceContext(submission_target='Unknown'), SourceContext(submission_method='email', submission_target='bad'),
                      SourceContext(submission_method='portal', submission_target='https://user:password@example.invalid/')):
            with self.assertRaises(ValidationError):
                validate(value, True)
        with self.assertRaises(DatabaseError), transaction.atomic():
            RFPIntakeSourceContext.objects.create(intake=legacy, submission_method='not_stated', submission_target='Invalid')
        current = rfp.intake(self.actor, self.case.pk, self.command['reference'], self.source.pk, self.received_at,
            'unknown', None, None, 'Separate receipt revision', rev(self.case),
            source_context=SourceContext(submission_method='not_stated'), context_attested=True)
        revision = RFPIntakeSourceContext.objects.get(intake=current)
        self.assertEqual(revision.submission_method, 'not_stated')
        with self.assertRaises(DatabaseError), transaction.atomic():
            RFPIntakeSourceContext.objects.create(intake=legacy, prospect_name='Stale source')
        with self.assertRaises(DatabaseError), transaction.atomic():
            RFPIntakeSourceContext.objects.filter(pk=revision.pk).update(submission_method='email')
