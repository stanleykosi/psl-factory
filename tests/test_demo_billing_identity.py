"""Synthetic demo data (D-216): Lagoon's billing identity is saved once, labelled, and shown on its invoice document."""
import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase

from apps.core.models import Case, ClientBillingIdentityRevision
from tests.test_seed_psl_demo import slow_clock


class DemoBillingIdentityTests(TestCase):
    def setUp(self):
        slow_clock(self)

    @classmethod
    def setUpTestData(cls):
        with tempfile.TemporaryDirectory() as folder:
            call_command('seed_psl_demo', credentials_file=str(Path(folder) / 'people.txt'), stdout=StringIO())

    def test_lagoon_gets_one_billing_identity_and_a_second_run_adds_nothing(self):
        from apps.core.management.commands._psl_demo_billing_identity import ADDRESS, LEGAL_NAME, billing_identity
        case = Case.objects.get(title='Lagoon Health · patient app')
        lines = []
        billing_identity(lines.append)
        billing_identity(lines.append)
        rows = ClientBillingIdentityRevision.objects.filter(case=case)
        self.assertEqual(rows.count(), 1, lines)
        self.assertEqual((rows[0].legal_name, rows[0].billing_address), (LEGAL_NAME, ADDRESS))
        self.assertEqual(rows[0].legal_name, 'Lagoon Health Limited')
        self.assertEqual(lines[-1], 'Lagoon billing identity: already saved')
