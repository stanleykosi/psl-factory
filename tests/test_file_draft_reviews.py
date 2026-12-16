import hashlib
import os
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from apps.agents.file_draft_reviews import can_retain, draft_digest, retain
from apps.agents.models import AgentJob, FileDraftReview
from apps.agents.upload_jobs import ROLES, run_once
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.pmo import gates, planning
from tests.helpers import rev, setup_case


class FileDraftReviewTests(TestCase):
    def setUp(self):
        self.actor, self.case = setup_case()
        self.client.force_login(self.actor)
        self.url = f'/api/v1/cases/{self.case.pk}/files'
        self.drafts = f'/api/v1/cases/{self.case.pk}/file-drafts'
        self.source = b'Synthetic work was observed.\nIndependent verification is pending.'
        self.fixture_output = {'summary': 'Original model summary', 'quotes': ['1'], 'gaps': ['Original question']}

    def queue(self, roles):
        with patch.dict(os.environ, {'OPENROUTER_MODEL': 'synthetic/model', 'OPENROUTER_API_KEY': 'fake'}), \
             patch('adapters.case_uploads.put') as store, patch('adapters.case_uploads.read', return_value=self.source), \
             patch('adapters.openrouter.review', side_effect=lambda *_: self.fixture_output.copy()):
            response = self.client.post(self.url, {'file': SimpleUploadedFile('review.txt', self.source)})
            self.assertEqual(response.status_code, 200, response.content)
            store.assert_called_once()
            upload = self.case.caseupload_set.get()
            self.assertEqual(upload.sha256, hashlib.sha256(self.source).hexdigest())
            for role in roles:
                response = self.client.post(f'/api/v1/cases/{self.case.pk}/files/{upload.pk}/drafts',
                                            {'role': role}, content_type='application/json')
                self.assertEqual(response.status_code, 202, response.content)
                self.assertTrue(run_once())
        return {job.role: job for job in AgentJob.objects.filter(upload=upload)}

    def review(self, job, **overrides):
        fields = {'draft': draft_digest(job), 'summary': 'Human-corrected summary',
                  'gaps': ['Confirm the responsible owner'], 'note': 'Checked the source'}
        return self.client.post(f'{self.drafts}/{job.pk}/review', {**fields, **overrides}, content_type='application/json')

    def test_all_specialists_consume_human_edits_with_original_excerpts_and_one_receipt(self):
        jobs = self.queue(ROLES)
        source = add_evidence(self.actor, self.case.pk, 'requirements', 'Synthetic release requirements', 'synthetic:release')
        candidate = gates.register_candidate(self.actor, self.case.pk, 'CHECK-1', source.pk, rev(self.case))
        self.assertContains(self.client.get(self.url), 'Original model summary')
        stale = self.review(jobs['A01'], draft='0' * 64)
        self.assertContains(stale, 'This draft changed', status_code=422)
        self.assertEqual(self.review(jobs['A01'], quotes=['Forged excerpt']).status_code, 422)
        self.assertFalse(FileDraftReview.objects.exists())
        details = {
            'A03': {'title': 'Investigate synthetic issue', 'owner': self.actor.pk, 'next_action': 'Check the record'},
            'A05': {'start': '2020-01-01', 'end': '2020-01-31'},
            'A06': {'occurred_at': timezone.now().isoformat(), 'purpose': 'Review trial'},
            'A07': {'candidate': candidate.pk, 'gate': next(iter(gates.GATE_OWNERS)), 'external_ref': 'synthetic:gate'},
        }
        for role, job in jobs.items():
            with self.subTest(role=role):
                accepted = self.review(job)
                self.assertEqual(accepted.status_code, 200, accepted.content)
                job.refresh_from_db()
                review = FileDraftReview.objects.get(job=job)
                self.assertEqual(review.draft_sha256, draft_digest(job))
                self.assertEqual(job.result['summary'], self.fixture_output['summary'])
                self.assertIn('Human-corrected summary', review.evidence.body)
                self.assertIn('Synthetic work was observed.', review.evidence.body)
                self.assertNotIn('Forged excerpt', review.evidence.body)
                self.assertEqual(accepted.json()['reviewed_evidence_id'], review.evidence_id)
                handoff = {'role': role, 'confirm': True, **details.get(role, {})}
                url = f'{self.drafts}/{job.pk}/handoff'
                response = self.client.post(url, handoff, content_type='application/json')
                self.assertEqual(response.status_code, 200, response.content)
                job.refresh_from_db()
                record = job.result['workflow_record']
                self.assertEqual(response.json()['workflow_record_id'], record)
                again = self.client.post(url, handoff, content_type='application/json')
                self.assertEqual(again.json()['workflow_record_id'], record)
                job.refresh_from_db()
                self.assertEqual(job.result['workflow_record'], record)
        _, packet = planning.packet(self.case, jobs['A04'].result['workflow_record'])
        self.assertEqual(packet['payload']['questions'][0]['detail'], 'Confirm the responsible owner')
        updated = self.client.get(self.url).json()['jobs']
        self.assertEqual({item['job_id'] for item in updated if item['status'] == 'reviewed'}, {job.pk for job in jobs.values()})

    def test_legacy_acceptance_preserves_model_output_and_revocation_blocks_review(self):
        job = self.queue(['A02'])['A02']
        grant = Grant.objects.get(case=self.case, user=self.actor, action='document.review')
        grant.active = False
        grant.save(update_fields=['active'])
        self.assertFalse(can_retain(self.actor, self.case))
        self.assertEqual(self.review(job).status_code, 403)
        self.assertFalse(FileDraftReview.objects.exists())
        grant.active = True
        grant.save(update_fields=['active'])
        retain(self.actor, self.case, job.pk, {'note': 'Checked the source'})
        self.assertEqual(FileDraftReview.objects.get(job=job).summary, self.fixture_output['summary'])
