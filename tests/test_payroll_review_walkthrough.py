from datetime import timedelta
from hashlib import sha256
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.core.models import Audit, Case
from apps.finance import payroll
from apps.finance.payroll_models import PayrollHRFollowup, PayrollInput, PayrollPublication, PayrollReview, PayrollReviewNote
from apps.identity import staff
from apps.identity.models import Grant
from apps.workflows import factory, factory_payroll as flow
from apps.workflows.models import FactoryWork
from tests.helpers import rev
from tests import railway_admitted_schedule_seed as admission_seed, railway_payroll_review_walkthrough_seed as sample
from tests.railway_batch_walkthrough_seed import PREVIEW_PROJECT
from tests.test_staff_profiles import configured


@patch.dict('os.environ', {'RAILWAY_PROJECT_ID': PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
                         'PSL_COMPOSED_WALKTHROUGH': '1', sample.GUARD: '1'})
@patch.object(admission_seed, 'ADMISSION_TENANT', 'staff-accounts')
@patch.object(admission_seed, 'ADMISSION_PROFILE', 'sample-reader')
class PayrollReviewWalkthroughTests(TestCase):
    def test_rejected_file_replacement_and_private_staff_match_return(self):
        setup = configured()
        owner, origin = setup['actor'], setup['scopes'][0]['case']
        reviewer = get_user_model().objects.create_user('psl-agent-trial')
        invitation, token = staff.invite(
            owner, origin.pk, 'sample-payroll-return-maker', 'Sample Payroll Owner', 'sample-payroll-return@example.invalid',
            ['case.read'], rev(origin), profile_key='sample-reader',
        )
        maker = staff.accept(token, 'Synthetic!payroll.return.421')
        data = sample.prepare(invitation.pk, maker.pk)
        self.assertEqual(sample.prepare(invitation.pk, maker.pk), {**data, 'preserved': True})
        case = Case.objects.get(pk=data['case'])
        work = FactoryWork.objects.get(pk=data['work'], case=case)
        original_head = work.source_head_id
        original = PayrollInput.objects.get(pk=data['original_input'], request__case=case)

        root = f'/api/v1/work/{work.pk}'
        inputs_page = f"/api/v1/projects/{case.pk}/payroll/requests/{data['request']}/inputs"

        def post(path, values):
            return self.client.post(root + path, values, content_type='application/json')

        def decide(kind, pk, verdict, operation, note=''):
            work.refresh_from_db()
            values = {'kind': 'payroll', 'expected_revision': work.revision, 'case_revision': rev(case),
                      'subject': kind, 'subject_id': pk, 'verdict': verdict, 'operation_key': operation,
                      'note': note, 'evidence_id': data['review_proof']}
            return post('/reviews', values)

        self.client.force_login(reviewer)
        missing = decide('input', original.pk, 'return', 'return-input')
        self.assertContains(missing, 'Enter a note', status_code=422)
        returned = decide('input', original.pk, 'return', 'return-input', sample.INPUT_NOTE)
        self.assertEqual(returned.status_code, 200, returned.content)
        input_return = PayrollReview.objects.get(input=original, verdict='return', actor=reviewer)
        self.assertEqual(PayrollReviewNote.objects.get(review=input_return).note, sample.INPUT_NOTE)

        def upload(key, content):
            return self.client.post(inputs_page, {'revision': rev(case),
                'provider': data['provider'], 'operation_key': key,
                'source_version': key, 'extracted_at': (timezone.now() - timedelta(seconds=1)).isoformat(),
                'control_total': '150', 'completeness': 'complete',
                'file': SimpleUploadedFile(key + '.csv', content.encode())}, follow=True)

        self.client.force_login(maker)
        self.assertEqual(payroll.review_note(maker, original, input_return), sample.INPUT_NOTE)
        self.assertEqual(payroll.review_note(reviewer, original, input_return), sample.INPUT_NOTE)
        rejected_response = upload('sample-bad-file', sample.REJECTED_CSV)
        self.assertEqual(rejected_response.status_code, 201, rejected_response.content)
        self.assertFalse(rejected_response.json()['input']['accepted'])
        rejected = PayrollInput.objects.get(request_id=data['request'], operation_key='sample-bad-file')
        self.assertEqual(rejected.payload, {})
        self.assertEqual(rejected.source_sha256, sha256(sample.REJECTED_CSV.encode()).hexdigest())
        self.assertEqual(rejected_response.json()['input']['id'], rejected.pk)
        self.assertNotContains(rejected_response, 'SYNTHETIC-UNAPPROVED-TEXT', status_code=201)
        corrected = upload('sample-corrected-file', sample.VALID_CSV)
        self.assertEqual(corrected.status_code, 201, corrected.content)
        self.assertTrue(corrected.json()['input']['accepted'])
        current = PayrollInput.objects.get(request_id=data['request'], operation_key='sample-corrected-file')
        self.assertGreater(current.version, rejected.version)
        self.assertFalse(current.reviews.exists())
        self.assertEqual(FactoryWork.objects.get(pk=work.pk).source_head_id, original_head)

        def replace_input(source):
            selected = {'request_id': data['request'], 'inputs': {
                'input_ids': [data['other_input'], source.pk], 'hr_snapshot_id': data['snapshot']}}
            return post('/corrections', {'line': flow.DEFINITION, 'expected_revision': work.revision,
                'case_revision': rev(case), 'source': selected, 'reason': 'Use the exact corrected sample source version.'})

        self.assertEqual(replace_input(rejected).status_code, 422)
        work.refresh_from_db()
        self.assertEqual(work.source_head_id, original_head)
        replaced = replace_input(current)
        self.assertEqual(replaced.status_code, 200, replaced.content)
        work.refresh_from_db()
        self.assertNotEqual(work.source_head_id, original_head)
        receipt = post('/payroll-operations', {
            'action': 'receive_hr', 'expected_revision': work.revision, 'case_revision': rev(case),
            'snapshot_id': data['snapshot'], 'evidence_id': data['hr_proof'],
        })
        self.assertEqual(receipt.status_code, 200, receipt.content)

        self.client.force_login(reviewer)
        for pk in (data['other_input'], current.pk):
            self.assertEqual(decide('input', pk, 'approve', f'approve-source-{pk}').status_code, 200)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        combined = flow.run(work, 'combine')
        self.assertEqual(decide('run', combined.pk, 'approve', 'approve-combination').status_code, 200)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        match = flow.run(work, 'match')
        page = self.client.get(root + '/payroll-operations')
        self.assertTrue(any(row['subject_id'] == match.pk and row['kind'] == 'match'
                            for row in page.json()['review']['subjects']))
        self.assertNotContains(page, 'E002')
        returned = decide('run', match.pk, 'return', 'return-match', sample.MATCH_NOTE)
        self.assertEqual(returned.status_code, 200, returned.content)
        match_return = PayrollReview.objects.get(run=match, verdict='return', actor=reviewer)
        self.assertEqual(payroll.review_note(reviewer, match, match_return), sample.MATCH_NOTE)
        self.assertContains(decide('run', match.pk, 'return', 'return-match', 'Different details'),
                            'Review operation note changed', status_code=422)

        def correction(run):
            return payroll.hr_correction(reviewer, case.pk, run.pk, 'review-correction',
                                         data['correction_proof'], rev(case))

        with self.assertRaisesMessage(ValidationError, 'exact F17 matching working sheet'):
            correction(combined)
        self.assertFalse(PayrollHRFollowup.objects.filter(run=match).exists())
        correction(match)
        self.assertTrue(PayrollHRFollowup.objects.filter(run=match, actor=reviewer).exists())
        note = PayrollReviewNote.objects.get(review__run=match)
        with self.assertRaisesMessage(DatabaseError, 'PSL immutable history'), transaction.atomic():
            PayrollReviewNote.objects.filter(pk=note.pk).update(note='Replaced history')
        self.assertFalse(PayrollPublication.objects.filter(request__case=case).exists())
        self.assertTrue(PayrollReview.objects.filter(pk=input_return.pk).exists())
        self.assertNotIn(sample.MATCH_NOTE, str(list(Audit.objects.filter(case=case).values_list('data', flat=True))))

        aggregate = get_user_model().objects.get(pk=data['recipient'])
        self.client.force_login(aggregate)
        denied = self.client.get(inputs_page)
        self.assertIn(denied.status_code, (403, 404))
        self.assertNotIn(rejected.source_sha256.encode(), denied.content)
        self.assertNotIn(sample.MATCH_NOTE.encode(), denied.content)
        Grant.objects.filter(case=case, user=reviewer, action='payroll.review').update(active=False)
        with self.assertRaises(PermissionDenied):
            payroll.review_note(maker, match, match_return)
