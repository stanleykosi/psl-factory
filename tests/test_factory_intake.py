from tests import current_factory_checks as factory_api
from django.test import TestCase
from apps.core.models import Case
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.workflows.models import FactoryWork
from apps.workflows.factory_views import intake_options
from tests.helpers import rev, setup_case


# Independently enumerated accepted intake paths, not derived from INTAKES.
EXPECTED_DEFINITIONS={
    'finance-bu/v1','finance-ledger/v1',
    'pmo-weekly-report/v1','pmo-leadership-report/v1','pmo-issues/v1','pmo-escalation/v1','pmo-minutes/v1',
    'engagement/v1','finance-schedules/v1','finance-ppe/v1','finance-forecast/v1',
    'finance-payroll/v1','pmo-emergency/v1','pmo-change/v1',
    'finance-accounts/v1','planning/v1','commercial/v1','delivery-release/v1',
    'delivery-hypercare/v1','delivery-go-live/v1','delivery-archive/v1',
    'delivery-handover/v1','delivery-closure/v1','pmo-finance/v1',
}


class FactoryIntakeTests(TestCase):
    def test_engagement_start_preserves_capture_while_background_requires_execution(self):
        actor, case = setup_case(username='engagement-background')
        self.client.force_login(actor)
        source = add_evidence(actor, case.pk, 'engagement_source', 'Synthetic client request', 'synthetic:email')
        def submit():
            return factory_api.start(self, case, rev(case), 'engagement/v1', 'DIRECT-ENGAGEMENT',
                                     {'route': 'B', 'evidence_id': source.pk}, background=True)
        Grant.objects.filter(user=actor, case=case, action='factory.execute').update(active=False)
        result = submit()
        self.assertEqual(result['background'], 'held')
        work = FactoryWork.objects.get(case=case)
        self.assertFalse(hasattr(work, 'background_progress'))
        Grant.objects.filter(user=actor, case=case, action='factory.execute').update(active=True)
        self.assertEqual(submit()['background'], 'queued')
        work.refresh_from_db()
        self.assertEqual(work.background_progress.status, 'queued')
        self.assertEqual(FactoryWork.objects.filter(case=case).count(), 1)

    def test_current_same_project_grants_drive_discovery_and_no_cross_project_union(self):
        actor,case=setup_case(username='synthetic-intake');self.client.force_login(actor)
        Grant.objects.filter(user=actor,case=case,action='report.read').update(active=False)
        self.assertEqual({row['definition'] for row in intake_options(actor)},EXPECTED_DEFINITIONS-{'pmo-weekly-report/v1','pmo-leadership-report/v1'})
        Grant.objects.filter(user=actor,case=case,action='report.read').update(active=True)
        self.assertEqual({row['definition'] for row in intake_options(actor)},EXPECTED_DEFINITIONS)
        Grant.objects.filter(user=actor).update(active=False)
        other=Case.objects.create(tenant='other-tenant',title='Private other project',kind='project',synthetic=True)
        Grant.objects.update_or_create(user=actor,case=case,action='factory.start',defaults={'active':True})
        Grant.objects.update_or_create(user=actor,case=case,action='case.read',defaults={'active':True})
        Grant.objects.create(user=actor,case=other,action='finance.read')
        Grant.objects.create(user=actor,case=other,action='case.read')
        self.assertEqual(intake_options(actor),[])
        line = 'pmo-finance/v1'
        self.assertEqual(factory_api.read(self, 'lines/projects', query={'line': line})['items'], [])
        self.assertNotIn('Private other project', str(factory_api.read(self, 'lines')))
        Grant.objects.update_or_create(user=actor,case=case,action='finance.read',defaults={'active':True})
        self.assertEqual([o['definition'] for o in intake_options(actor)],['pmo-finance/v1'])
        items = factory_api.read(self, 'lines/projects', query={'line': line})['items']
        self.assertEqual([item['case_id'] for item in items], [str(case.pk)])
        Grant.objects.filter(user=actor,case=case,action='factory.start').update(active=False)
        self.assertEqual(intake_options(actor),[])

    def test_queue_has_one_context_preserving_start_action_and_chooser_reuses_native_forms(self):
        actor,case=setup_case(username='synthetic-intake-layout');self.client.force_login(actor)
        self.assertEqual(factory_api.queue(self, 'active', q='<script>& project'), [])
        menu = factory_api.read(self, 'lines')
        keys = {item['key'] for item in menu['items']}
        expected = EXPECTED_DEFINITIONS
        if menu['report_lines']:
            self.assertEqual({item['kind'] for item in menu['report_lines']},
                             {'accounts', 'units', 'receivables', 'forecast'})
            expected = {line for line in expected if not line.startswith('finance-')}
        self.assertEqual(keys, expected)
        for option in menu['items']:
            with self.subTest(line=option['key']):
                self.assertTrue(option['can_submit_via_api'])
                self.assertEqual(option['submit_url'], '/api/v1/work')
                self.assertIn('background', option['request_schema']['properties'])
                choices = factory_api.read(self, 'lines/projects', query={'line': option['key']})
                self.assertIn(str(case.pk), [item['case_id'] for item in choices['items']])
        self.assertNotIn('rfp-response/v1', keys)
        factory_api.read(self, 'lines/projects', query={'line': 'rfp-response/v1'}, status=403)
        self.assertEqual(FactoryWork.objects.count(),0)

    def test_authentication_method_revocation_and_legacy_invoice_entry_are_preserved(self):
        factory_api.read(self, 'lines', status=401)
        actor,case=setup_case(username='synthetic-intake-method');self.client.force_login(actor)
        factory_api.send(self, 'lines', {'line': 'planning/v1'}, status=405)
        factory_api.read(self, 'work', query={'queue': 'not-a-queue'}, status=422)
        self.assertIn('pmo-finance/v1', [item['key'] for item in factory_api.read(self, 'lines')['items']])
        actor.is_active=False;actor.save(update_fields=['is_active'])
        factory_api.read(self, 'lines', status=401)
        self.assertEqual(FactoryWork.objects.count(),0)
