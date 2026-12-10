"""Live round 6 (10 Dec 2026), findings 40 and 41: the primary contact is added on the engagement's own details form, and the
contract value is read from the signed proposal's price."""
import json
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.core.models import ClientContactRevision
from apps.core.services import add_evidence
from apps.pmo import sow_document
from apps.pmo.commercial import adopt_signed, capture_response
from apps.policy.engagement_validators import REGISTER
from apps.workflows import factory, factory_engagement
from tests.helpers import rev
from tests.test_commercial_changes import approvals, delivered, fixture, proposal
from tests.test_engagement_intake import activate
from tests.test_factory_engagement import assign, setup

PERSON = {'client_name': 'Ibadan Dairies', 'name': 'Funmi Adeyemi', 'role': 'Head of supply', 'email': 'funmi@example.invalid'}


class InlineContactTests(TestCase):
    def ready(self):
        f = setup()
        a, c = f['a'], f['c']
        factory.run_until_wait(f['w'].pk)
        assign(f)
        factory.run_until_wait(f['w'].pk)
        rules = json.loads(Path('fixtures/engagement-intake.json').read_text())['registration']
        activate(a, c, REGISTER, {**rules, 'required_details': {'planned_start': False, 'client_contact': True}}, f['policy'])
        f['plan'] = add_evidence(a, c.pk, 'plan', 'Synthetic actual plan', 'synthetic:details-plan')
        f['w'].refresh_from_db()
        return f

    def details(self, f, key, **extra):
        return {'reference': 'SYN-DETAILS', 'plan_id': f['plan'].pk, 'evidence_id': f['e'].pk, 'key': key, 'checked': True, **extra}

    def test_a_contact_without_an_email_is_refused_and_nothing_is_recorded(self):
        f = self.ready()
        a, c, w = f['a'], f['c'], f['w']
        with self.assertRaisesMessage(ValidationError, 'email'):
            factory_engagement.human(a, w.pk, w.revision, rev(c), 'details', self.details(f, 'no-email', contact={**PERSON, 'email': ' '}))
        with self.assertRaisesMessage(ValidationError, 'valid email'):
            factory_engagement.human(a, w.pk, w.revision, rev(c), 'details', self.details(f, 'bad-email', contact={**PERSON, 'email': 'not-an-email'}))
        self.assertFalse(ClientContactRevision.objects.filter(case=c).exists())

    def test_the_contact_is_added_with_the_engagements_own_record_as_evidence(self):
        f = self.ready()
        a, c, w = f['a'], f['c'], f['w']
        saved = factory_engagement.human(a, w.pk, w.revision, rev(c), 'details', self.details(f, 'with-contact', contact=PERSON, contact_id=None))
        contact = ClientContactRevision.objects.get(case=c, purpose='project')
        self.assertEqual((contact.name, contact.email, contact.role, contact.client_name), (PERSON['name'], PERSON['email'], PERSON['role'], PERSON['client_name']))
        self.assertEqual(contact.evidence_id, f['e'].pk)
        self.assertEqual(saved.contact_id, contact.pk)

    def test_registering_in_one_step_adds_the_contact(self):
        f = self.ready()
        a, c, w = f['a'], f['c'], f['w']
        body = {'value': 'SYN-DETAILS', 'role': 'PMO Lead', 'plan_id': f['plan'].pk, 'evidence_id': f['e'].pk, 'key': 'one-step', 'details_id': None,
                'details': self.details(f, 'ignored', contact=PERSON, contact_id=None)}
        factory_engagement.human(a, w.pk, w.revision, rev(c), 'register', body)
        self.assertEqual(ClientContactRevision.objects.filter(case=c, purpose='project').count(), 1)
        self.assertIsNotNone(factory_engagement.engagement.current_registration(c))

    def test_the_contact_cannot_be_added_and_picked_at_once(self):
        f = self.ready()
        a, c, w = f['a'], f['c'], f['w']
        with self.assertRaisesMessage(ValidationError, 'not both'):
            factory_engagement.human(a, w.pk, w.revision, rev(c), 'details', self.details(f, 'both', contact=PERSON, contact_id=1))


class ContractValueTests(TestCase):
    def test_the_signed_proposals_price_is_the_contract_value(self):
        a, c, e, t = fixture()
        self.assertIsNone(sow_document.signed_price(a, c))
        v = proposal(a, c, e)
        approvals(a, c, v)
        receipt = delivered(a, c, v, t)
        response = capture_response(a, c.pk, v.pk, receipt.pk, 'signed', e['signature'].pk, 'PM verified matching signed artifact', rev(c))
        from tests.signature_helpers import packet_for
        packet_for(a, c, e, v)
        adopt_signed(a, c.pk, v.pk, response.pk, rev(c))
        with mock.patch.object(sow_document, 'price', return_value=('NGN', Decimal('3828000'))):
            self.assertEqual(sow_document.signed_price(a, c)['total'], '3828000')
            self.assertEqual(sow_document.signed_price(a, c)['currency'], 'NGN')
        with mock.patch.object(sow_document, 'price', return_value=None):
            self.assertIsNone(sow_document.signed_price(a, c))


class DeliveryWorkNameTests(TestCase):
    """Finding 42: the delivery work Planning's hand-off starts is named for its project, not by its stored hand-off reference."""

    def test_the_handoff_work_is_named_for_its_project_and_other_work_is_not_renamed(self):
        from apps.core.presentation import handoff_work_name
        project = {'title': 'Ibadan Dairies · supplier ordering app', 'synthetic': False, 'kind': 'project'}
        self.assertEqual(handoff_work_name('delivery-release/v1', 'planning-packet-295', project), 'Delivery · Ibadan Dairies · supplier ordering app')
        self.assertIsNone(handoff_work_name('delivery-release/v1', 'REL-2027-01', project))
        self.assertIsNone(handoff_work_name('planning/v1', 'planning-packet-295', project))

    def test_the_project_journey_and_my_work_use_it(self):
        from apps.core.factory_api.work import titled
        from apps.core.project_journey import work_timeline
        from apps.workflows.models import FactoryWork
        f = setup()
        FactoryWork.objects.filter(pk=f['w'].pk).update(definition='delivery-release/v1', request={'reference': 'planning-packet-295'})
        work = FactoryWork.objects.get(pk=f['w'].pk)
        self.assertEqual(titled(work), f'Delivery · {work.case.title}')
        row = work_timeline(FactoryWork.objects.filter(pk=work.pk), 1)['items'][0]
        self.assertEqual((row['line'], row['reference']), (f'Delivery · {work.case.title}', None))
