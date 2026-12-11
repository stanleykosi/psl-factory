"""Live round 7 (10 Dec 2026), findings 43 to 46: milestone amounts from the signed SOW, the receipt's contact, the delivery work's name
and the contract-stage count."""
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.test import TestCase

from apps.core.models import ClientContactRevision
from apps.core.presentation import handoff_work_name
from apps.finance import project_money
from apps.pmo import sow_document
from apps.pmo.commercial import adopt_signed, capture_response
from apps.pmo.plan_revision_models import PlannedMilestone
from apps.workflows import factory_engagement
from tests.helpers import rev
from tests.test_commercial_changes import approvals, delivered, fixture, proposal
from tests.test_engagement_round6 import PERSON, InlineContactTests


STAGES = [{'name': 'Contract signed', 'percent': '30', 'trigger': 'Signing'}, {'name': 'UAT passed', 'percent': '40', 'trigger': 'UAT passed'},
          {'name': 'Full rollout', 'percent': '30', 'trigger': 'Go-live'}]
SPLIT = SimpleNamespace(payload={'billing_stages': STAGES})


def signed_project():
    a, c, e, t = fixture()
    v = proposal(a, c, e)
    approvals(a, c, v)
    receipt = delivered(a, c, v, t)
    response = capture_response(a, c.pk, v.pk, receipt.pk, 'signed', e['signature'].pk, 'PM verified matching signed artifact', rev(c))
    from tests.signature_helpers import packet_for
    packet_for(a, c, e, v)
    adopt_signed(a, c.pk, v.pk, response.pk, rev(c))
    return a, c, e


class MilestoneAmountTests(TestCase):
    def test_plan_milestones_show_the_signed_sows_split_and_unbilled_ones_show_none(self):
        a, c, e = signed_project()
        with mock.patch.object(sow_document, 'price', return_value=('NGN', Decimal('3828000'))), \
                mock.patch.object(sow_document, 'records', return_value={'split': SPLIT}):
            split = sow_document.signed_price(a, c)['split']
            self.assertEqual([str(row['amount']) for row in split], ['1148400.00', '1531200.00', '1148400.00'])
            first = split[1]
            PlannedMilestone.objects.create(case=c, packet=e['signature'], position=1, phase='Phase 1', name='First billed', weeks=2, start_week=1,
                                            end_week=2, billing_stage={k: first[k] for k in ('name', 'percent', 'trigger')})
            PlannedMilestone.objects.create(case=c, packet=e['signature'], position=2, phase='Phase 2', name='Unbilled', weeks=2, start_week=3,
                                            end_week=4, billing_stage=None)
            rows = {row['label']: row for row in project_money.projection(a, c)['rows']}
        self.assertEqual(rows['First billed']['amount'], first['amount'])
        self.assertEqual(rows['First billed']['currency'], 'NGN')
        self.assertEqual([s['label'] for s in rows['First billed']['sources']], ['From the signed SOW'])
        self.assertIsNone(rows['Unbilled']['amount'])
        self.assertEqual(rows['Unbilled']['sources'], [])
        # finding 47: no billing stage, so nothing for PSL to confirm; a billed one without an amount still waits on the reviewed terms
        self.assertEqual(rows['Unbilled']['missing_reason'], 'No billing stage')
        self.assertIsNone(rows['First billed']['missing_reason'])

    def test_the_stage_count_includes_the_stage_due_on_signing(self):
        from apps.core.project_journey import finance_facts
        a, c, e = signed_project()
        PlannedMilestone.objects.create(case=c, packet=e['signature'], position=1, phase='Phase 1', name='Only milestone', weeks=2, start_week=1,
                                        end_week=2, billing_stage=STAGES[-1])
        PlannedMilestone.objects.create(case=c, packet=e['signature'], position=2, phase='Phase 2', name='Second', weeks=2, start_week=3,
                                        end_week=4, billing_stage=STAGES[1])
        with mock.patch('apps.pmo.planning_revision.costing_stages', return_value=STAGES):
            self.assertEqual(finance_facts(a, c)['stages'], 3)


class DeliveryNameTests(TestCase):
    def test_the_stored_release_reference_is_also_named_for_the_project(self):
        project = {'title': 'Ibadan Dairies · supplier ordering app', 'synthetic': False, 'kind': 'project'}
        for reference in ('planning-packet-295', 'Release · planning-packet-295'):
            self.assertEqual(handoff_work_name('delivery-release/v1', reference, project), 'Delivery · Ibadan Dairies · supplier ordering app')
        self.assertIsNone(handoff_work_name('delivery-release/v1', 'Release · REL-2027-01', project))


class ReceiptContactTests(InlineContactTests):
    def test_a_contact_recorded_on_the_client_page_still_shows_on_the_registered_receipt(self):
        f = self.ready()
        a, c, w = f['a'], f['c'], f['w']
        page = ClientContactRevision.objects.create(case=c, purpose='project', customer='', evidence=f['e'], actor=a, number=1, **PERSON)
        body = {'value': 'SYN-DETAILS', 'role': 'PMO Lead', 'plan_id': f['plan'].pk, 'evidence_id': f['e'].pk, 'key': 'page-contact',
                'details_id': None, 'details': self.details(f, 'ignored', contact_id=page.pk)}
        factory_engagement.human(a, w.pk, w.revision, rev(c), 'register', body)
        self.client.force_login(a)
        data = self.client.get(f'/api/v1/work/{w.pk}/engagement').json()
        self.assertEqual(data['contact']['name'], PERSON['name'])
