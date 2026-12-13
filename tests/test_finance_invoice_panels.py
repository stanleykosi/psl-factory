from types import SimpleNamespace
from uuid import uuid4

from django.test import SimpleTestCase

from apps.core.factory_api.work import FINANCE_INVOICE, panels_for


class FinanceInvoicePanelTests(SimpleTestCase):
    def test_invoice_work_only_advertises_readable_applicable_panels(self):
        for request in ({'usage_id': 4}, {'preparation': 8}, {'handoff': 12}):
            with self.subTest(request=request):
                work = SimpleNamespace(pk=24, case_id=uuid4(), definition=FINANCE_INVOICE,
                                       request=request, invoice_id=72, status='waiting')
                panels, output = panels_for(work, {})
                keys = [panel['key'] for panel in panels]
                self.assertIsNone(output)
                self.assertNotIn('invoice-preparation', keys)
                self.assertEqual('invoice-milestone-proof' in keys, 'handoff' in request)
                self.assertIn('invoice', keys)
                self.assertIn('invoice-draft-stop', keys)
                for panel in panels:
                    self.assertTrue(panel['contract_path'], panel['url'])
