from types import SimpleNamespace
from uuid import uuid4

from django.test import SimpleTestCase

from apps.core.factory_api.work import FINANCE_INVOICE, panels_for
from apps.workflows import line_stations


class FinanceInvoicePanelTests(SimpleTestCase):
    def test_usage_and_fixed_fees_show_their_own_evidence_and_explicit_send_step(self):
        for kind, source in [('usage', 'accepted usage'), ('fixed_contract', 'the billing preparation')]:
            with self.subTest(kind=kind):
                from apps.workflows.factory import AWAITING_INVOICE_SEND
                work = SimpleNamespace(definition=FINANCE_INVOICE, request={'preparation': {'kind': kind}},
                                       invoice_id=None, status='waiting', cancel_requested=False, finding=AWAITING_INVOICE_SEND)
                row = {'invoice_decisions': [SimpleNamespace(verdict='approve', authority={'invoice_finance_lead': True})]}
                stations, _ = line_stations.progress(work, row)
                self.assertEqual([s['key'] for s in stations], ['prepare', 'send', 'paid'])
                titles = {s.key: s.label for s in line_stations.invoice_preparation_steps(work, row)}
                self.assertEqual(titles['evidence'], f'Check {source}')
                self.assertEqual(titles['match'], 'Check the billing terms')
                self.assertEqual(titles['issue'], 'Confirm issue')
                self.assertFalse(line_stations.next_step(work, {**row, 'needs_me': True}, 'prepare', set())['for_you'])
                offered = line_stations.next_step(work, {**row, 'can_release_invoice': True}, 'prepare', set())
                self.assertTrue(offered['for_you'])
                self.assertIn('Issue invoice', offered['text'])
                pending = {**row, 'jobs': [object()], 'invoice_sending': True}
                self.assertNotIn('Issue invoice', line_stations.next_step(work, pending, 'prepare', set())['text'])
                steps = {s.key: s.label for s in line_stations.invoice_preparation_steps(work, pending)}
                self.assertNotEqual(steps['issue'], 'Confirm issue')
                detail = {s.key: s for s in line_stations.invoice_preparation_steps(work, row)}
                self.assertEqual(detail['issue'].kind, line_stations.PERSON)
                running = {s.key: s for s in line_stations.invoice_preparation_steps(work, pending)}
                self.assertNotEqual(running['issue'].kind, line_stations.PERSON)

    def test_invoice_work_only_advertises_readable_applicable_panels(self):
        for request in ({'usage_id': 4}, {'preparation': 8}, {'handoff': 12}):
            with self.subTest(request=request):
                work = SimpleNamespace(pk=24, case_id=uuid4(), definition=FINANCE_INVOICE,
                                       request=request, invoice_id=72, status='waiting')
                panels, output = panels_for(work, {})
                keys = [panel['key'] for panel in panels]
                self.assertIsNone(output)
                self.assertNotIn('invoice-preparation', keys)
                self.assertEqual(keys, ['invoice-stations'])
                self.assertEqual(panels[0]['url'], '/api/v1/work/24/invoice-stations')
                for panel in panels:
                    self.assertTrue(panel['contract_path'], panel['url'])
