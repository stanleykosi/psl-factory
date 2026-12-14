"""HTTP evidence for nullable outcome settings and explicit actual submission targeting."""
from django.test import TestCase,Client
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import reference_values
from apps.policy.rfp_outcome_validators import COMPONENT,METHOD
from apps.pmo.models import RFPOutcome,RFPDisposition
from tests import factory_rfp_helpers as helpers
from tests import test_rfp as native
from tests.helpers import rev


class FactoryRFPOutcomeConsoleTests(TestCase):
    @classmethod
    def setUpTestData(cls):cls.data=helpers.configured()

    def test_nullable_settings_lifecycle_invalid_stale_and_denied_controls(self):
        actor, case = self.data['actor'], self.data['case']
        self.client.force_login(actor)
        root = f'/api/v1/setup/{case.pk}/policy-configurations'

        def draft(method):
            return draft_operator_policy(actor, case.pk, COMPONENT, {'method': method},
                                         self.data['evidence']['policy_decision'].pk, timezone.now())

        def advance(config, action, *, state_id=None, status=200, client=None):
            data = {'case_revision': rev(case), 'state_id': state_id or config.states.latest('pk').pk,
                    'transition': action}
            result = (client or self.client).post(f'{root}/{config.pk}/review', data, content_type='application/json')
            self.assertEqual(result.status_code, status, result.content)

        first = draft(None)
        self.assertIsNone(reference_values(first)[0]['method'])
        initial = first.states.latest('pk').pk
        advance(first, 'validated')
        advance(first, 'active', state_id=initial, status=409)
        advance(first, 'active')
        invalid = draft('automatically_use_latest_version')
        advance(invalid, 'validated', status=422)
        self.assertEqual(invalid.states.latest('pk').state, 'draft')
        self.assertEqual(first.states.latest('pk').state, 'active')
        current = draft(METHOD)
        advance(current, 'validated')
        advance(current, 'active')
        self.assertEqual(reference_values(current)[0]['method'], METHOD)
        self.assertEqual(first.states.latest('pk').state,'superseded')
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(actor)
        advance(current, 'revoked', client=csrf, status=403)
        Grant.objects.filter(case=case,user=actor,action='policy.configure').update(active=False)
        with self.assertRaises(PermissionDenied):
            draft(METHOD)
        Grant.objects.filter(case=case,user=actor,action='policy.activate').update(active=False)
        advance(current, 'revoked', status=403)
        self.assertEqual(current.states.latest('pk').state,'active')
        self.assertIn('no-store', self.client.get(root)['Cache-Control'])

    def test_outcome_explicitly_targets_each_actual_submission_without_a_method(self):
        f=self.data;a=f['actor'];case=f['case'];e=f['evidence'];self.client.force_login(a)
        first_response=native.response(a,case,e);native.approve(a,case,e,first_response)
        first=native.submit(a,case,e,f['template'],first_response)
        revised=dict(e)
        revised['rfp_response']=add_evidence(a,case.pk,'rfp_response','Revised actually submitted response','synthetic:second-response')
        second_response=native.response(a,case,revised);native.approve(a,case,revised,second_response)
        second=native.submit(a,case,revised,f['template'],second_response)
        work=helpers.start(f)
        url = f'/api/v1/work/{work.pk}/rfp-outcome'
        api = f'/api/v1/work/{work.pk}/bid-outcomes'
        panel = self.client.get(api).json()
        self.assertEqual(panel['submission_count'], 2)
        self.assertIsNone(panel['selection_policy_id'])
        self.assertTrue(panel['selection_required'])
        self.assertEqual({row['id'] for row in panel['submissions']}, {first.pk, second.pk})

        def record(target, verdict):
            work.refresh_from_db()
            data = {'expected_revision': work.revision, 'case_revision': rev(case),
                    'submission_id': target, 'role': 'Client', 'verdict': verdict,
                    'observed_at': timezone.now().isoformat(), 'evidence_id': e['rfp_outcome'].pk,
                    'note': 'Actual received result identifies this submitted version'}
            return self.client.post(url, data, content_type='application/json')

        for submission, result in [(second,'lost'), (first,'won')]:
            posted = record(submission.pk, result)
            self.assertEqual(posted.status_code, 200, posted.content)
            self.assertTrue(RFPOutcome.objects.filter(submission=submission, result=result).exists())
        self.assertEqual(RFPOutcome.objects.filter(submission__response__rfp__case=case).count(), 2)
        self.assertFalse(RFPDisposition.objects.filter(rfp__case=case).exists())
        self.assertIn(record(999999999, 'won').status_code, (404, 422))
        self.assertEqual(RFPOutcome.objects.filter(submission__response__rfp__case=case).count(),2)
        multiple = self.client.get(api).json()
        self.assertEqual(multiple['submission_count'], 2)
        self.assertEqual({item['id'] for item in multiple['submissions']}, {first.pk, second.pk})
        self.assertTrue(multiple['selection_required'])
        self.assertIsNone(multiple['handoff'])
        for submission, verdict in ((first, 'won'), (second, 'lost')):
            exact = self.client.get(api, {'submission_id': submission.pk}).json()
            self.assertEqual(exact['outcome']['submission_id'], submission.pk)
            self.assertEqual(exact['outcome']['result'], verdict)
        self.assertEqual(self.client.get(api, {'submission_id': 999999999}).status_code, 404)
