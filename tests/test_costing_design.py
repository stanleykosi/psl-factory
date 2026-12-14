from django.test import TestCase

from apps.identity.models import Grant
from tests.costing_helpers import fixture, run


class CostingDesignTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data = fixture()
        cls.costing_run = run(cls.data)

    def test_rule_and_examples_render_saved_facts_with_structured_reads_retained(self):
        data = self.data
        self.client.force_login(data['actor'])
        for kind, record in [('rule', data['rule']), ('oracle', data['oracle'])]:
            page = self.client.get(f"/api/v1/projects/{data['case'].pk}/costing/sources/{kind}/{record.pk}")
            self.assertEqual(page.status_code, 200, page.content)
            self.assertIn('no-store', page['Cache-Control'])
            self.assertEqual(page.json()['payload'], record.payload)
            self.assertEqual(page.json()['evidence_id'], record.evidence_id)
            self.assertTrue(page.json()['reviews'])
        Grant.objects.filter(case=data['case'], user=data['actor'], action='costing.source.read').update(active=False)
        for kind, record in [('rule', data['rule']), ('oracle', data['oracle'])]:
            url = f"/api/v1/projects/{data['case'].pk}/costing/sources/{kind}/{record.pk}"
            self.assertEqual(self.client.get(url).status_code, 403)

    def test_calculation_and_workbench_hide_amounts_without_source_access(self):
        data = self.data
        self.client.force_login(data['actor'])
        home = f"/api/v1/projects/{data['case'].pk}/costing"
        url = f'{home}/calculations/{self.costing_run.pk}'
        self.assertEqual(self.client.get(url).json()['outputs'], self.costing_run.result['values'])
        self.assertContains(self.client.get(url), '20.00')
        self.assertIn(self.costing_run.pk, [row['id'] for row in self.client.get(home).json()['runs']])
        Grant.objects.filter(case=data['case'], user=data['actor'], action='costing.source.read').update(active=False)
        self.assertIsNone(self.client.get(url).json()['outputs'])
        self.assertNotContains(self.client.get(home), '20.00')

    def test_report_is_a_pure_observation_with_fresh_private_source_checks(self):
        from apps.core.read_observation import observation_scope
        from apps.pmo.costing import report

        data = self.data
        with observation_scope():
            result = report(data['actor'], data['case'].pk, self.costing_run.pk)
        self.assertEqual(result['result']['values'][0]['value'], '20.00')
        Grant.objects.filter(case=data['case'], user=data['actor'],
                             action='costing.source.read').update(active=False)
        with observation_scope():
            self.assertNotIn('result', report(data['actor'], data['case'].pk, self.costing_run.pk))