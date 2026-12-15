from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.documents.models import PublicationReceipt
from apps.identity.models import Grant
from apps.pmo import delivery, delivery_closure
from apps.pmo.delivery_documents import draft_delivery_document
from apps.pmo.models import DeliveryRecord
from tests.helpers import rev
from tests.test_factory_hypercare import setup


class ReleaseEnvironmentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.sample = setup(configure=False)

    def test_hypercare_api_records_exact_environment_and_preserves_go_live_receipt(self):
        self.assertEqual(connection.vendor, 'postgresql')
        f = self.sample
        ready = f.ready()
        released_at = timezone.now()
        proof = f.e['completion']
        url = f'/api/v1/work/{f.work.pk}/stability/events'
        environment = 'Preview · Synthetic tenant'
        payload = {'action': 'release', 'private_log_id': None, 'expected_revision': f.work.revision,
            'case_revision': rev(f.case), 'readiness_id': ready.pk, 'released_at': released_at.isoformat(),
            'reference': 'SAMPLE-ACTUAL-RELEASE-LOG', 'evidence_id': proof.pk, 'note': 'Exact sample observation'}
        reader = get_user_model().objects.create_user(username='release-evidence-reader')
        Grant.objects.bulk_create([Grant(case=f.case, user=reader, action=action)
            for action in ('case.read', 'delivery.read', 'factory.read')])
        self.client.force_login(reader)
        def submit(value):
            return self.client.post(url, dict(payload, environment=value), content_type='application/json')

        view = self.client.get(url)
        self.assertEqual(view.status_code, 200, view.content)
        self.assertFalse(view.json()['can_record_release'])
        for field in ('readiness_ids', 'private_logs', 'release_evidence'):
            self.assertEqual(view.json()[field], [])
        self.assertEqual(submit(environment).status_code, 403)

        self.client.force_login(f.actor)
        self.assertTrue(self.client.get(url).json()['can_record_release'])
        for invalid in ('x' * 161, 'Two\nlines'):
            response = submit(invalid)
            self.assertEqual(response.status_code, 422, response.content)
        self.assertFalse(DeliveryRecord.objects.filter(dossier=f.d, kind='release_outcome').exists())
        saved = submit(f' {environment} ')
        self.assertEqual(saved.status_code, 201, saved.content)
        release = delivery.valid_release(f.d)
        self.assertEqual(release.data['deployment_environment'], environment)
        self.assertEqual(release.evidence_id, proof.pk)
        self.assertEqual(release.parent_id, ready.pk)
        self.assertFalse(release.snapshot['deployment_dispatched'])

        self.client.force_login(reader)
        view = self.client.get(url)
        self.assertEqual(view.status_code, 200, view.content)
        self.assertFalse(view.json()['can_record_release'])
        self.assertNotContains(view, payload['reference'])
        facts = delivery.release_observations(f.case, [f.d.pk])[f.d.pk]
        self.assertEqual(facts['environment'], environment)
        self.assertEqual(facts['released_at'], released_at)
        self.assertIn(payload['reference'], str(facts))

        inputs = {key: f.evidence(kind).pk for key, kind in [('checklist', 'deployment_checklist'),
            ('incident_reporting', 'incident_reporting'), ('rollback', 'rollback_plan')]}
        version = draft_delivery_document(f.actor, f.case.pk, f.d.pk, 'go_live', f.t.pk, inputs, rev(f.case))
        receipt = f.publish(version)
        pm = f.evidence('signature', 'Exact sample PM signature')
        client = f.evidence('signature', 'Exact sample Client signature')
        outcome = delivery_closure.accept_go_live(f.actor, f.case.pk, f.d.pk, receipt.pk, pm.pk, client.pk,
            'Exact signatures for the published report', rev(f.case), attestation=f.attestation(receipt, pm, client))
        self.assertEqual(delivery_closure.accepted_go_live(f.d).pk, outcome.pk)
        self.assertEqual(PublicationReceipt.objects.get(publication__version=version).pk, receipt.pk)

    def test_native_entry_unchanged_for_historical_absence_and_bounded_readback(self):
        f = self.sample
        delivery.capture_release(f.actor, f.case.pk, f.d.pk, None, timezone.now(), 'SAMPLE-HISTORICAL-RELEASE',
                                 f.e['completion'].pk, 'Legacy entry without a reported environment', rev(f.case))
        release = DeliveryRecord.objects.get(dossier=f.d, kind='release_outcome')
        self.assertNotIn('deployment_environment', release.data)
        self.assertFalse(release.snapshot['readiness_preceded'])
        with CaptureQueriesContext(connection) as captured:
            facts = delivery.release_observations(f.case, [f.d.pk])
        self.assertEqual(len(captured), 1)
        self.assertIsNone(facts[f.d.pk]['environment'])

    def test_protected_release_proof_keeps_environment_and_reference_out_of_both_views(self):
        f = self.sample
        proof = f.evidence('approval_source', 'Restricted exact source')
        marker = 'Protected deployment marker'
        release = delivery.capture_release(f.actor, f.case.pk, f.d.pk, None, timezone.now(), marker, proof.pk,
            'Native protected release', rev(f.case), deployment_environment=marker)
        self.assertEqual(release.data['deployment_environment'], marker)
        self.assertEqual(delivery.release_observations(f.case, [f.d.pk]), {})
        self.client.force_login(f.actor)
        for path in (f'/api/v1/projects/{f.case.pk}/delivery-overview', f'/api/v1/work/{f.work.pk}/stability'):
            self.assertNotContains(self.client.get(path), marker)
