"""The new demo bid: logged by the PMO Lead, set up as the other demo projects are, nothing advanced (psl-demo only)."""
import tempfile
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase

from apps.agents.models import CaseUpload
from apps.core.management.commands.demo_new_bid import CLIENT, LABEL, REFERENCE, STAGES
from apps.core.models import Case, ClientContactRevision, Evidence
from apps.identity.models import Grant
from apps.pmo.models import RFPCase
from apps.pmo.rfp_intake_upload import SOURCE
from apps.policy.models import Configuration
from apps.policy.services import active_component, reference_values
from apps.workflows.models import FactoryWork
from tests.test_seed_psl_demo import slow_clock


def person(name):
    return get_user_model().objects.get(username=name + '@psl-demo.test')


class DemoNewBidTests(TestCase):
    def setUp(self):
        slow_clock(self)

    @classmethod
    def setUpTestData(cls):
        with tempfile.TemporaryDirectory() as folder:
            call_command('seed_psl_demo', credentials_file=str(Path(folder) / 'people.txt'), stdout=StringIO())

    def run_command(self):
        out = StringIO()
        call_command('demo_new_bid', stdout=out)
        return out.getvalue()

    def counts(self, case):
        return (Evidence.objects.filter(case=case).count(), Configuration.objects.filter(case=case).count(),
                Grant.objects.filter(case=case).count(), Case.objects.count())

    def test_the_pmo_lead_logs_the_bid_with_its_pdf_and_the_project_is_set_up_without_advancing(self):
        with patch('adapters.case_uploads.bucket', return_value=(object(), 'demo')), \
                patch('adapters.case_uploads.put') as stored:
            output = self.run_command()
        stored.assert_called_once()
        bid = RFPCase.objects.select_related('case', 'current_intake').get(tenant='psl-demo', reference=REFERENCE)
        case, intake, kemi = bid.case, bid.current_intake, person('kemi.adebayo')
        self.assertEqual((case.tenant, case.synthetic, case.kind, case.title), ('psl-demo', True, 'project', 'Bid ' + REFERENCE))
        self.assertEqual(intake.actor, kemi)
        self.assertEqual(Evidence.objects.get(pk=intake.evidence_id).source, SOURCE)
        self.assertTrue(CaseUpload.objects.filter(case=case, actor=kemi, name__endswith='.pdf').exists())
        self.assertIn('through the received-bid service', output)
        # The people behind each role, as on Kora and Lagoon.
        roles = {(row['role'], row['user_id']) for row in reference_values(active_component('D05.role_principal_assignments', case))}
        tunde, folake, ada = person('tunde.bello'), person('folake.bello'), person('ada.okafor')
        for role, user in (('PM', tunde), ('PMO Lead', kemi), ('Head of PMO', kemi), ('CEO', folake), ('Finance', ada)):
            self.assertIn((role, user.pk), roles)
        matrix = reference_values(active_component('D05.decision_action_matrix', case))[0]
        self.assertEqual(matrix['rfp']['assignment_roles'], ['PMO Lead'])
        terms = reference_values(active_component('D12.stage_terms', case))
        self.assertEqual([(row['stage'], row['amount']) for row in terms], [(stage, amount) for stage, amount, _ in STAGES])
        self.assertEqual(ClientContactRevision.objects.get(case=case, purpose='project').client_name, CLIENT)
        for component in ('OPS.factory_rfp_execution', 'OPS.factory_engagement_execution', 'OPS.factory_commercial_execution',
                          'OPS.factory_planning_execution', 'D11.adapter_configuration_refs', 'D11.client_signature_contract'):
            self.assertIsNotNone(active_component(component, case), component)
        # Every demo record the command wrote says it is synthetic demo data.
        made = Evidence.objects.filter(case=case, source='synthetic:psl-demo')
        self.assertTrue(made.exists())
        for row in made.exclude(kind__in=('p14_parameter', 'p14_rule', 'p14_review', 'p14_oracle', 'p14_inputs')):
            self.assertIn('demo', row.body.lower(), row.kind)
        self.assertTrue(made.filter(body__contains=LABEL).exists())
        # Nothing is advanced: no line has started, and the PMO Lead's first step is to choose the PM.
        self.assertFalse(FactoryWork.objects.filter(case=case).exists())
        client = Client()
        client.force_login(kemi)
        screen = client.get(f'/api/v1/received-bids/{case.pk}/assignment')
        self.assertEqual(screen.status_code, 200, screen.content)
        self.assertIsNone(screen.json()['assignment'])
        # 5 Dec 2026: the PMO Lead may choose any of the PMO team (Tunde, already PM, among them) or take it herself.
        from apps.pmo.rfp_assignment_queue import pmo_staff
        offered = {row['id'] for row in screen.json()['nominees']}
        self.assertEqual(offered, set(pmo_staff(case).values_list('user_id', flat=True)))
        self.assertLessEqual({tunde.pk, kemi.pk}, offered)
        # A second run adds nothing.
        before = self.counts(case)
        self.run_command()
        self.assertEqual(self.counts(case), before)

    def test_without_upload_storage_the_bid_is_recorded_from_an_evidence_source(self):
        with patch('adapters.case_uploads.put') as stored:
            output = self.run_command()
        stored.assert_not_called()
        bid = RFPCase.objects.select_related('case', 'current_intake').get(tenant='psl-demo', reference=REFERENCE)
        self.assertEqual(bid.current_intake.actor, person('kemi.adebayo'))
        source = Evidence.objects.get(pk=bid.current_intake.evidence_id)
        self.assertEqual(source.kind, 'rfp_intake')
        self.assertIn(LABEL, source.body)
        self.assertIn('private upload storage is not configured', output)
        self.assertFalse(FactoryWork.objects.filter(case=bid.case).exists())


class DemoNewBidGuardTests(TestCase):
    def test_refuses_without_the_synthetic_demo(self):
        with self.assertRaises(CommandError):
            call_command('demo_new_bid', stdout=StringIO())
        self.assertFalse(RFPCase.objects.filter(reference=REFERENCE).exists())
