from types import SimpleNamespace
from uuid import uuid4

from django.test import SimpleTestCase

from apps.core.factory_api.work import FINANCE_INVOICE, panels_for
from apps.workflows import line_stations


class FinanceInvoicePanelTests(SimpleTestCase):
    def test_usage_and_fixed_fees_show_their_own_evidence_and_explicit_send_step(self):
        for kind, source in [('usage', 'accepted usage'), ('fixed_contract', 'the billing preparation')]:
            with self.subTest(kind=kind):
                work = SimpleNamespace(definition=FINANCE_INVOICE, request={'preparation': {'kind': kind}},
                                       invoice_id=None, status='waiting')
                row = {'invoice_decisions': [SimpleNamespace(verdict='approve', authority={'invoice_finance_lead': True})]}
                stations, _ = line_stations.progress(work, row)
                self.assertEqual([s['key'] for s in stations], ['prepare','send','paid'])
                steps = {s.key:s for s in line_stations._invoice_steps(work,row)}
                self.assertEqual(steps['evidence'].label, f'Check {source}')
                self.assertEqual(steps['match'].label, 'Check the billing terms')
                self.assertEqual(steps['issue'].label, 'Confirm issue')
                self.assertEqual(steps['issue'].kind,line_stations.PERSON)
                self.assertNotEqual(next(s for s in line_stations._invoice_steps(work, {'jobs':[object()]})
                                         if s.key=='issue').kind,line_stations.PERSON)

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
                for panel in panels:
                    self.assertTrue(panel['contract_path'], panel['url'])
