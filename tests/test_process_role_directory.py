from unittest.mock import patch

from django.test import Client, TestCase, TransactionTestCase

from apps.core.services import add_evidence
from apps.core.models import Case
from apps.workflows import native_stations
from apps.workflows.models import FactoryWork
from tests.helpers import rev, setup_case
from tests.process_role_helpers import role_accounts


class ProcessRoleDirectoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.author, cls.case = setup_case(username='process-catalogue-owner')
        cls.actors = role_accounts(cls.case)

    def test_six_roles_see_the_complete_catalogue_and_only_their_available_intakes(self):
        pmo = {'pmo-issues', 'engagement', 'commercial', 'pmo-minutes', 'pmo-escalation', 'pmo-weekly-report',
               'pmo-leadership-report', 'pmo-emergency', 'pmo-change', 'planning',
               'delivery-release', 'delivery-hypercare', 'delivery-go-live', 'delivery-archive',
               'delivery-handover', 'delivery-closure'}
        finance = {'finance-ledger','finance-accounts','finance-schedules','finance-ppe','finance-forecast','pmo-finance'}
        expected = {f'P{i:02}' for i in range(1, 64)} | {f'F{i:02}' for i in range(1, 46)}
        for role, actor in self.actors.items():
            with self.subTest(role=role):
                self.client.force_login(actor)
                response = self.client.get('/api/v1/processes')
                self.assertEqual(response.status_code, 200)
                items = response.json()['items']
                self.assertEqual(len(items), 108)
                flags = {item['process']: item['intake_available'] for item in items}
                self.assertSetEqual(set(flags), expected)
                self.assertEqual(sum(item['project_handoff'] for item in items), 63)
                # 2 Dec 2026: the PMO Lead also starts the invoice from a completed milestone (pmo-finance).
                available = {line+'/v1' for line in {'pmo_head': pmo | {'pmo-finance'}, 'finance_head': finance}.get(role, set())}
                if role == 'ceo':
                    # The CEO's role offers every line (D-217); BU totals and payroll need a reader rule naming her.
                    available = {line+'/v1' for line in pmo | finance}
                for item in items:
                    self.assertEqual(item['intake_available'], item['line'] in available, item['process'])
                menu = self.client.get('/api/v1/lines').json()
                visible = {line for line in available if not menu['report_lines'] or not line.startswith('finance-')}
                self.assertEqual({r['key'] for r in menu['items']}, visible)
                print(f'ROLE_DIRECTORY {role} {len(flags)} processes; {sum(flags.values())} intake choices', flush=True)
        self.assertEqual(Client().get('/api/v1/processes').status_code, 401)

    def test_role_scoped_engagement_api_creates_source_and_rejects_foreign_case(self):
        actor = self.actors['pmo_head']
        evidence = add_evidence(self.author, self.case.pk, 'engagement_source', 'Sample client request', 'Synthetic brief')
        data = {'line':'engagement/v1', 'case_id': str(self.case.pk), 'case_revision': rev(self.case),
                'idempotency_key':'role-source-intake', 'reference':'TEST-ENGAGEMENT-ROLE',
                'intake': {'route':'B','evidence_id':evidence.pk}}
        self.client.force_login(self.actors['finance_head'])
        # D-217: engagement is not a Finance line, so the Finance Lead is refused before any project is read.
        self.assertEqual(self.client.post('/api/v1/work',data,content_type='application/json').status_code, 403)
        self.client.force_login(actor)
        foreign = Case.objects.create(tenant='separate-role-catalogue',title='Different organisation',kind='project',synthetic=True)
        self.assertEqual(self.client.post('/api/v1/work',{**data,'case_id':str(foreign.pk)},content_type='application/json').status_code,404)
        accepted = self.client.post('/api/v1/work',data,content_type='application/json')
        self.assertEqual(accepted.status_code,200,accepted.content)
        work = FactoryWork.objects.get(actor=actor,case=self.case,definition='engagement/v1')
        self.assertEqual(accepted.json()['work_id'], work.pk)
        self.assertEqual(self.client.get(f'/api/v1/work/{work.pk}').status_code, 200)


class VerifiedDepartmentReadingTests(TransactionTestCase):
    @patch('apps.agents.specialist_packets.no_source_review', return_value=frozenset())
    @patch.object(native_stations, "no_handoff_processes", new=lambda: frozenset())   # bid intake no longer hands off (11 Dec 2026); the mechanics are process-independent
    def test_verified_bid_reading_and_assistant_outcome_follow_the_receipt_reader(self, _no_source_review):
        from django.utils import timezone
        from apps.agents.specialist_memory import outcome_sources, sources_for
        from apps.agents.specialist_models import SpecialistReading
        from apps.pmo import rfp
        from tests.native_station_helpers import assert_waiting, finish_station, start_station
        from tests.test_rfp import fixture

        actor, case, proof, _, _ = fixture(record_intake=False)
        intake = rfp.intake(actor, case.pk, 'ROLE-CHECK', proof['rfp_intake'].pk, timezone.now(),
                           'not_stated', None, None, 'Synthetic invitation to bid', rev(case))
        work = start_station(self, 'P45', intake)
        users = role_accounts(case)
        member = users['pmo_member']
        assert_waiting(self, work)
        report = SpecialistReading.objects.filter(work=work, status='ready').first()
        self.assertIsNotNone(report)
        self.assertFalse(sources_for(member, [case.pk], ['planning/v1'], work_id=work.pk))
        assignment = rfp.assign(actor, case.pk, actor, 'CEO', proof['policy_decision'].pk, 'Recorded appointment', rev(case))
        finish_station(self, work, assignment)
        citations = sources_for(member, [case.pk], ['planning/v1'], work_id=work.pk)
        self.assertIn(f'/work/{work.pk}', [citation['url'] for citation in citations])
        self.assertIn(report.pk, [item['record']['pk'] for item in citations])
        self.assertEqual(outcome_sources(member, [case.pk], ['planning/v1'])[0]['record']['field'], 'native_station_receipt')
        outside = users['finance_head']
        self.assertFalse(sources_for(outside, [case.pk], ['planning/v1'], work_id=work.pk))
        self.assertFalse(outcome_sources(outside, [case.pk], ['planning/v1']))
