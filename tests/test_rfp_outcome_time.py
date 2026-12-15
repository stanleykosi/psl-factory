"""Timestamp precision and current-time guards for bid outcome requests."""
from datetime import timedelta
import time

from django.db import connection
from django.test import TestCase
from django.utils import timezone

from apps.pmo.models import RFPOutcome, RFPSubmission
from apps.workflows import factory
from tests import factory_rfp_helpers as helpers
from tests.helpers import rev


class RFPOutcomeTimeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data = helpers.configured()
        cls.work = helpers.start(cls.data)
        response, _ = helpers.reviewed_document(cls.data, cls.work)
        factory.run_until_wait(cls.work.pk)
        cls.submission = RFPSubmission.objects.get(response=response)

    def setUp(self):
        self.assertEqual(connection.vendor, 'postgresql')
        self.client.force_login(self.data['actor'])
        self.url = f'/api/v1/work/{self.work.pk}/rfp-outcome'

    def post_outcome(self, observed):
        self.work.refresh_from_db()
        return self.client.post(self.url, {
            'expected_revision': self.work.revision,
            'case_revision': rev(self.data['case']), 'submission_id': self.submission.pk,
            'role': 'Client', 'verdict': 'won', 'observed_at': observed,
            'evidence_id': self.data['evidence']['rfp_outcome'].pk,
            'note': 'Actual evidenced synthetic customer award with seconds precision',
        }, content_type='application/json')

    def test_seconds_local_http_outcome_preserves_native_time_guards(self):
        # Wait only for the next real whole second after the native receipt.
        # Neither the clock nor the internal submission workflow is mocked.
        observed = self.submission.submitted_at.replace(microsecond=0) + timedelta(seconds=1)
        delay = (observed - timezone.now()).total_seconds()
        if delay > 0:
            time.sleep(delay)
        with timezone.override('America/New_York'):
            for invalid in [self.submission.submitted_at - timedelta(seconds=1),
                            timezone.now() + timedelta(days=1)]:
                result = self.post_outcome(timezone.localtime(invalid).isoformat())
                self.assertEqual(result.status_code, 422, result.content)
                self.assertFalse(RFPOutcome.objects.filter(submission=self.submission).exists())
            result = self.post_outcome(timezone.localtime(observed).isoformat())
        self.assertEqual(result.status_code, 200, result.content)
        outcome = RFPOutcome.objects.get(submission=self.submission)
        self.assertEqual(outcome.observed_at, observed)
        self.assertGreater(outcome.observed_at, self.submission.submitted_at)
        self.assertEqual(outcome.result, 'won')
