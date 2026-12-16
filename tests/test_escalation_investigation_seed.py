from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.test import TestCase

from apps.agents.models import AgentRun
from apps.core.models import Audit, Case
from apps.documents.models import Publication, PublicationReceipt
from apps.identity.models import Grant
from apps.pmo.models import EscalationDecision, EscalationRequest, Issue
from apps.workflows import factory_escalation
from apps.workflows.models import FactoryAttempt, FactoryWork
from tests import railway_escalation_investigation_seed as seed
from tests.helpers import rev


class EscalationInvestigationFixtureTests(TestCase):
    def test_live_exact_issue_clock_reaches_separate_trial_refusal_without_delivery(self):
        self.assertEqual(connection.vendor, 'postgresql')
        trial = get_user_model().objects.create_user(seed.TRIAL)
        sample = seed.prepare()
        self.assertEqual(seed.prepare(), {**sample, 'preserved': True})
        work = FactoryWork.objects.select_related('case').get(pk=sample['work'])
        case = Case.objects.get(pk=seed.CASE_ID)
        request = EscalationRequest.objects.get(pk=sample['request'])
        self.assertNotEqual(work.actor_id, trial.pk)
        self.client.force_login(trial)
        from tests import current_factory_checks as api
        path = f'work/{work.pk}/escalation'
        starting = api.read(self, path)
        self.assertIsNone(api.row(trial, work)['escalation']['progress'])
        self.assertEqual(starting['problem']['reference'], seed.REFERENCE)
        self.assertNotIn(seed.OTHER_REFERENCE, str(starting))

        def observe_live(seconds):
            self.assertEqual(seconds, seed.WINDOW_SECONDS)
            work.refresh_from_db()
            claim = FactoryAttempt.objects.get(activity__work=work, activity__kind='ACT03', phase='started', fence=work.fence)
            native = claim.observation['native']
            self.assertEqual((native['request'], native['profile'], native['issue_state']),
                             (sample['request'], sample['profile'], sample['issue_state']))
            self.assertEqual(native['timing']['acknowledgement_status'], 'OVERDUE')
            self.assertTrue(native['timing']['client_24h'])
            panel = api.row(trial, work)['escalation']
            self.assertTrue(panel['progress']['watching'])
            self.assertEqual(panel['progress']['label'], 'Investigating the blocker and who needs to decide.')
            page = api.read(self, path)
            self.assertEqual(page['problem']['reference'], seed.REFERENCE)
            self.assertNotIn(seed.OTHER_REFERENCE, str(page))
            self.assertEqual(page['client_decisions'], [])
            with transaction.atomic():
                Grant.objects.filter(user=trial, case=case, action='issue.read').update(active=False)
                restricted = self.client.get('/api/v1/' + path)
                self.assertIn(restricted.status_code, (403, 404))
                self.assertNotContains(restricted, seed.REFERENCE, status_code=restricted.status_code)
                transaction.set_rollback(True)
            self.assertFalse(request.decisions.exists())
            self.assertFalse(AgentRun.objects.filter(case=case, provider='deterministic-escalation-investigation-v1').exists())

        with patch.object(seed, 'sleep', side_effect=observe_live) as pause:
            result = seed.observe(work.pk)
        pause.assert_called_once_with(seed.WINDOW_SECONDS)
        self.assertEqual(result['request'], sample['request'])
        self.assertEqual(result['issue'], sample['issue'])
        waiting = api.read(self, path)
        self.assertIsNone(api.row(trial, work)['escalation']['progress'])
        self.assertEqual([option['role'] for option in waiting['client_decisions'] if 'reject' in option['verdicts']],
                         [seed.ROLE])
        self.assertFalse(api.row(trial, work)['escalation']['receipts'])
        self.assertFalse(request.decisions.exists())
        work.refresh_from_db()
        self.assertEqual(work.status, 'waiting')
        self.assertIsNone(work.lease_until)

        stale = {'action': 'decide_client_action', **api.versions(work), 'delegated': False,
                 'request_id': sample['other_request'], 'role': seed.ROLE, 'verdict': 'reject',
                 'note': 'The synthetic dependency can be handled internally.'}
        api.send(self, path, stale, status=422)
        self.assertFalse(request.decisions.exists())
        self.assertFalse(EscalationDecision.objects.filter(request_id=sample['other_request']).exists())
        exact = {**stale, 'request_id': sample['request']}
        api.send(self, path, exact)
        decision = EscalationDecision.objects.get(request=request)
        self.assertEqual((decision.actor_id, decision.role, decision.verdict), (trial.pk, seed.ROLE, 'reject'))
        self.assertEqual(decision.authority, {'D05.role_principal_assignments': sample['authority']})
        after = api.read(self, path)
        self.assertEqual(after['client_decisions'], [])
        self.assertIn(decision.pk, [entry['id'] for entry in after['history'] if entry['verdict'] == 'reject'])
        self.assertFalse(api.row(trial, work)['escalation']['receipts'])
        self.assertEqual(Issue.objects.get(pk=sample['issue']).current.status, 'Open')
        self.assertIsNone(factory_escalation.document(work))
        self.assertFalse(Publication.objects.filter(factory_work=work).exists())
        self.assertFalse(PublicationReceipt.objects.filter(publication__factory_work=work).exists())
        self.assertEqual(Audit.objects.filter(case=case, action=seed.OBSERVATION).count(), 1)
        with self.assertRaisesMessage(RuntimeError, 'fresh exact escalation claim'):
            seed.observe(work.pk)
