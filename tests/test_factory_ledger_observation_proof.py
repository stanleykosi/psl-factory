from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from apps.agents.models import CaseUpload
from apps.core.evidence_access import public_timeline
from apps.core.models import Audit, Case
from apps.finance.models import LedgerCheck, LedgerDecision
from apps.identity.models import Grant
from apps.workflows.factory_ledger_observation_proof import ATTACHED
from apps.workflows.models import FactoryWork
from tests import railway_ledger_observation_proof_seed as sample
from tests.helpers import rev


class LedgerObservationProofTests(TestCase):
    def test_api_private_proof_round_trip_remains_unverified(self):
        trial = get_user_model().objects.create_user(sample.TRIAL)
        with patch.dict('os.environ', {sample.GUARD: '1'}):
            data = sample.prepare()
        work = FactoryWork.objects.select_related('case').get(pk=data['work'])
        self.client.force_login(trial)
        url = f'/api/v1/work/{work.pk}/incumbent-reference'
        payload = {'expected_revision': work.revision, 'case_revision': rev(work.case),
                   'lineage_id': data['lineage'], 'evidence_id': data['observations']['multiple'], 'outcome': 'multiple',
                   'file': SimpleUploadedFile(sample.PNG_NAME, sample.PNG_BYTES, content_type='image/png')}
        with patch('adapters.case_uploads.put') as store:
            submitted = self.client.post(url + '/observations', payload)
        self.assertEqual(submitted.status_code, 201, submitted.content)
        store.assert_called_once()
        check_id = submitted.json()['record_id']
        readback = self.client.get(url)
        self.assertEqual(readback.status_code, 200, readback.content)
        self.assertTrue(readback.json()['has_attachment'])
        self.assertIsNone(readback.json()['verified'])
        with patch('adapters.case_uploads.read', return_value=sample.PNG_BYTES):
            response = self.client.get(f'{url}/observations/{check_id}')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b''.join(response.streaming_content), sample.PNG_BYTES)
        self.assertFalse(LedgerDecision.objects.filter(verification_id=check_id, verdict='approve').exists())

    def test_proof_upload_rejects_a_string_and_json_observation_needs_no_file(self):
        trial = get_user_model().objects.create_user(sample.TRIAL)
        with patch.dict('os.environ', {sample.GUARD: '1'}):
            data = sample.prepare()
        work = FactoryWork.objects.select_related('case').get(pk=data['work'])
        self.client.force_login(trial)
        payload = {'expected_revision': work.revision, 'case_revision': rev(work.case),
                   'lineage_id': data['lineage'], 'outcome': 'multiple', 'evidence_id': data['observations']['multiple']}
        for invalid in ('false.pdf', ''):
            response = self.client.post(data['observation_path'], {**payload, 'file': invalid})
            self.assertEqual(response.status_code, 422, response.content)
            self.assertEqual(response.json()['code'], 'invalid_input')
        self.assertFalse(LedgerCheck.objects.filter(lineage_id=data['lineage']).exists())
        response = self.client.post(data['decision_path'], {'action': 'observe', **payload}, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertFalse(self.client.get(data['decision_path']).json()['has_attachment'])
        check = LedgerCheck.objects.get(lineage_id=data['lineage'])
        self.assertEqual((check.status, check.payload['state']), ('held', 'multiple'))
        self.assertFalse(Audit.objects.filter(case=work.case, action=ATTACHED).exists())

    def test_unknown_and_multiple_hold_with_exact_private_attachment_and_original_proof(self):
        trial=get_user_model().objects.create_user(sample.TRIAL)
        with patch.dict('os.environ',{sample.GUARD:'1'}):
            data=sample.prepare()
            self.assertEqual(sample.prepare(),{**data,'preserved':True})
        case=Case.objects.get(pk=data['case'])
        work=FactoryWork.objects.get(pk=data['work'])
        self.client.force_login(trial)
        panel = self.client.get(data['decision_path']).json()
        self.assertTrue(panel['can_observe'])
        self.assertFalse(panel['has_attachment'])

        def observe(choice,proof,body=sample.PNG_BYTES):
            current = self.client.get(data['decision_path']).json()
            return self.client.post(data['observation_path'], {
                'expected_revision': current['expected_revision'], 'case_revision': current['case_revision'],
                'lineage_id': data['lineage'], 'outcome': choice, 'evidence_id': data['observations'][proof],
                'file':SimpleUploadedFile(sample.PNG_NAME,body,content_type='image/png'),
            })

        with patch('adapters.case_uploads.put') as store, patch('adapters.case_uploads.discard_unbound') as discard:
            self.assertContains(observe('found','unknown'),'selected outcome must match',status_code=422)
            self.assertContains(observe('unknown','unknown',b'invalid PNG'),'valid PNG screenshot',status_code=422)
            store.assert_not_called()
            store.side_effect=OSError('simulated storage failure')
            self.assertContains(observe('unknown','unknown'),'Private proof storage is unavailable',status_code=422)
            discard.assert_called_once_with(store.call_args.args[0])
        self.assertFalse(LedgerCheck.objects.filter(lineage_id=data['lineage']).exists())
        self.assertFalse(Audit.objects.filter(case=case,action=ATTACHED).exists())

        retained={}
        with patch('adapters.case_uploads.put',side_effect=retained.__setitem__):
            first_result = observe('unknown', 'unknown')
            self.assertEqual(first_result.status_code, 201, first_result.content)
            first=LedgerCheck.objects.get(lineage_id=data['lineage'])
            self.assertEqual(first.status,'held')
            self.assertEqual(first_result.json()['record_id'], first.pk)
            unresolved = self.client.get(data['decision_path']).json()
            self.assertEqual(unresolved['observation']['state'], 'unknown')
            self.assertIsNone(unresolved['verified'])
            self.assertTrue(unresolved['has_attachment'])
            next_result = observe('multiple', 'multiple')
            self.assertEqual(next_result.status_code, 201, next_result.content)
        checks=list(LedgerCheck.objects.filter(lineage_id=data['lineage']).order_by('pk'))
        self.assertEqual([(x.pk,x.status,x.payload['state']) for x in checks],
                         [(first.pk,'held','unknown'),(checks[1].pk,'held','multiple')])
        self.assertFalse(CaseUpload.objects.filter(case=case).exists())
        self.assertFalse(public_timeline(case).filter(action=ATTACHED).exists())

        independent=get_user_model().objects.get(pk=data['independent'])
        self.client.force_login(independent)
        decision=self.client.get(data['decision_path'])
        self.assertEqual(decision.status_code, 200, decision.content)
        self.assertTrue(decision.json()['has_attachment'])
        self.assertNotIn('approve', decision.json()['review_options'])
        self.assertEqual(decision.json()['check_id'], next_result.json()['record_id'])
        files = [f"{data['observation_path']}/{c.pk}" for c in checks]
        with patch('adapters.case_uploads.read',side_effect=lambda proof:retained[proof.key]) as storage:
            for path in files:
                response=self.client.get(path)
                self.assertEqual(response.status_code,200)
                self.assertIn('no-store',response['Cache-Control'])
                self.assertEqual(b''.join(response.streaming_content),sample.PNG_BYTES)
            self.assertEqual(storage.call_count,2)
            Grant.objects.filter(case=case,user=trial,action='ledger.verify').update(active=False)
            self.assertFalse(self.client.get(data['decision_path']).json()['has_attachment'])
            self.assertEqual(self.client.get(files[1]).status_code,403)
            self.assertEqual(storage.call_count,2)
        self.assertFalse(LedgerDecision.objects.filter(verification__lineage_id=data['lineage'],verdict='approve').exists())
