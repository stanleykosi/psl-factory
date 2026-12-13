"""Live production test, finding 63 (13 Dec 2026): Engagement project details with a new contact, confirmed and read back."""
import json
from pathlib import Path

from django.test import TestCase

from apps.core.models import ClientContactRevision
from apps.core.services import add_evidence
from apps.policy.engagement_validators import REGISTER
from apps.workflows import factory
from tests.helpers import rev
from tests.test_engagement_intake import activate
from tests.test_factory_engagement import assign, setup

PERSON = {'client_name': 'Ogun Fresh Farms Ltd', 'name': 'Tunde Bakare', 'role': 'MD', 'email': 'tunde@example.invalid'}


class EngagementDetailsReadBackTests(TestCase):
    def ready(self):
        f = setup()
        a, c = f['a'], f['c']
        factory.run_until_wait(f['w'].pk)
        assign(f)
        factory.run_until_wait(f['w'].pk)
        rules = json.loads(Path('fixtures/engagement-intake.json').read_text())['registration']
        activate(a, c, REGISTER, {**rules, 'required_details': {'planned_start': False, 'client_contact': True}}, f['policy'])
        f['plan'] = add_evidence(a, c.pk, 'plan', 'Synthetic actual plan', 'synthetic:details-plan')
        f['url'] = f'/api/v1/work/{f["w"].pk}/engagement'
        self.client.force_login(a)
        return f

    def post(self, f, key, **extra):
        f['w'].refresh_from_db()
        capture = self.client.get(f['url']).json()['capture']['id']
        body = {'action': 'details', 'capture_id': capture, 'expected_revision': f['w'].revision, 'case_revision': rev(f['c']), 'reference': 'OGUN-1',
                'plan_id': f['plan'].pk, 'evidence_id': f['e'].pk, 'key': key, 'checked': True, 'planned_start': '2026-12-20',
                'brief': 'Order and delivery app', 'contact_id': None, **extra}
        return self.client.post(f['url'], body, content_type='application/json')

    def test_one_confirm_saves_the_contact_and_the_details_and_they_read_back(self):
        f = self.ready()
        response = self.post(f, 'k1', contact=PERSON)
        self.assertEqual(response.status_code, 201, response.content)
        read = self.client.get(f['url']).json()
        self.assertEqual(read['details']['brief'], 'Order and delivery app')
        self.assertEqual(read['details']['planned_start'], '2026-12-20')
        self.assertEqual(read['contact']['name'], 'Tunde Bakare')

    def test_details_still_read_back_when_the_contact_has_since_been_replaced(self):
        f = self.ready()
        self.assertEqual(self.post(f, 'k1', contact=PERSON).status_code, 201)
        newer = ClientContactRevision.objects.filter(case=f['c'], purpose='project', customer='').order_by('-number').first()
        ClientContactRevision.objects.create(case=f['c'], purpose='project', customer='', evidence=newer.evidence, actor=f['a'], number=newer.number + 1,
                                             client_name=PERSON['client_name'], name='Ada Obi', role='CTO', email='ada@example.invalid')
        read = self.client.get(f['url']).json()
        self.assertEqual(read['details']['brief'], 'Order and delivery app')
        self.assertEqual(read['details']['planned_start'], '2026-12-20')

    def test_the_client_is_read_from_the_project_title_when_no_contact_is_recorded(self):
        from apps.core.models import Case
        f = self.ready()
        Case.objects.filter(pk=f['c'].pk).update(title='Ogun Fresh Farms · order and delivery app')
        read = self.client.get(f['url']).json()
        self.assertIsNone(read['contact'])
        self.assertEqual(read['client_name'], 'Ogun Fresh Farms')
        self.assertEqual(self.post(f, 'k1', contact=PERSON).status_code, 201)
        self.assertEqual(self.client.get(f['url']).json()['client_name'], PERSON['client_name'])

    def test_a_title_without_a_client_falls_back_to_the_bids_prospect_name_or_nothing(self):
        from apps.pmo.sow_document import client_of
        f = self.ready()
        c = f['c']
        c.title = 'Order and delivery app'
        self.assertIsNone(client_of(c))


class SignedTotalForTheEngagementPmTests(TestCase):
    def test_the_engagement_pm_reads_the_signed_total_without_a_finance_read_grant(self):
        from decimal import Decimal
        from unittest import mock

        from django.contrib.auth import get_user_model
        from django.core.exceptions import PermissionDenied

        from apps.identity.models import Grant
        from apps.pmo import sow_document
        from apps.pmo.commercial import adopt_signed, capture_response
        from tests.signature_helpers import packet_for
        from tests.test_commercial_changes import approvals, delivered, fixture, proposal

        a, c, e, t = fixture()
        v = proposal(a, c, e)
        approvals(a, c, v)
        receipt = delivered(a, c, v, t)
        response = capture_response(a, c.pk, v.pk, receipt.pk, 'signed', e['signature'].pk, 'PM verified matching signed artifact', rev(c))
        packet_for(a, c, e, v)
        adopt_signed(a, c.pk, v.pk, response.pk, rev(c))
        pm = get_user_model().objects.create_user('engagement-pm', password='x')
        Grant.objects.create(case=c, user=pm, action='engagement.capture')
        with mock.patch.object(sow_document, 'price', return_value=('NGN', Decimal('12906000'))):
            with self.assertRaises(PermissionDenied):
                sow_document.signed_price(pm, c)
            self.assertEqual(sow_document.signed_price(pm, c, 'engagement.capture')['total'], '12906000')
