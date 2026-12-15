"""Verify exact schedule review, private values and revoked source authority."""

from copy import deepcopy
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.agents.schedules import investigate
from apps.finance import schedules
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_schedules as flow
from apps.identity.models import Grant
from tests.helpers import rev
from tests.schedule_helpers import detail, fixture, review, row


class ScheduleHistoryScopeTests(TestCase):
    def test_metadata_history_cannot_read_values_and_exact_report_checks_original_authority(self):
        f = fixture()
        case = f['case']
        marker = 'synthetic-private-licence-line'
        policy = draft_operator_policy(f['actor'], case.pk, 'OPS.factory_schedules_execution',
            {'definition':flow.DEFINITION,'max_steps':40,'max_tokens':50000,'tokens_per_call':100,'max_children':100,'max_depth':3,'lease_seconds':30,'max_age_seconds':86400,'required_evidence_kinds':[flow.KIND],'information_resolver_id':None,'executor_id':None,'review_role':None,'provider':'synthetic_factory_v1','enabled':True}, f['e']['policy_decision'].pk, timezone.now() - timedelta(seconds=1))
        transition(f['actor'], policy.pk, 'validated')
        transition(f['actor'], policy.pk, 'active')
        payload = deepcopy(f['values']['detail'])
        payload['rows'] = [row(f, marker, '-873.19'), row(f, 'synthetic-maintenance', '-126.81')]
        line = flow.start(f['actor'], case.pk, 'SCHEDULE-SCOPE', 'income', f['parent'].pk,
                          f['e']['income_detail'].pk, payload, 'schedule-scope', rev(case))
        factory.run_until_wait(line.pk)
        line.refresh_from_db()
        work = flow.schedule(line)
        url = f'/api/v1/work/{line.pk}/finance-schedule'
        self.client.force_login(f['reviewer'])
        self.assertContains(self.client.get(url), marker)
        with self.assertRaises(ValidationError):
            schedules.approved(work)
        decision = review(f, work)
        self.assertEqual(schedules.approved(work).pk, decision.pk)
        envelope = self.client.get(url)
        self.assertEqual(envelope.json()['review_id'], decision.pk)
        self.assertContains(envelope, '-873.19')


        agent_marker = 'synthetic-protected-finding-label'
        detail(f, [row(f, agent_marker, None)], reference='held-investigation-source')
        investigation = investigate(f['actor'], case.pk, rev(case))
        self.assertIn(agent_marker, str(investigation.result['findings']))

        reader = get_user_model().objects.create_user('schedule-metadata-only-reader')
        Grant.objects.bulk_create([Grant(case=case, user=reader, action=action)
                                   for action in ['case.read', 'finance.read', 'schedules.read', 'factory.read']])
        self.client.force_login(reader)
        with CaptureQueriesContext(connection) as captured:
            metadata = self.client.get(url)
        self.assertEqual(metadata.status_code, 200, metadata.content)
        self.assertEqual(metadata.json()['review_id'], decision.pk)
        self.assertIsNone(metadata.json()['income'])
        self.assertIsNone(metadata.json()['result'])
        for secret in (marker, '-873.19', agent_marker):
            self.assertNotContains(metadata, secret)
        queries = [entry['sql'] for entry in captured.captured_queries if 'finance_schedulework' in entry['sql']]
        self.assertTrue(queries)
        self.assertTrue(all('"finance_schedulework"."payload"' not in sql and
                            '"finance_schedulework"."snapshot"' not in sql for sql in queries))
        self.assertFalse(any('"agents_agentrun"."result"' in entry['sql']
                             for entry in captured.captured_queries))
        self.client.force_login(f['reviewer'])
        Grant.objects.filter(case=case, user=f['actor'], action='schedules.prepare').update(active=False)
        with self.assertRaises(PermissionDenied):
            schedules.approved(work)
        stale = self.client.get(url)
        self.assertEqual(stale.json()['review_id'], decision.pk)
        self.assertNotContains(stale, marker)
        self.assertIsNone(stale.json()['result'])
