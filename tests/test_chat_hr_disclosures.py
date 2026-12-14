import json
from types import SimpleNamespace

from django.test import TestCase

from apps.agents import chat_hr_disclosures as chat
from apps.finance import hrfinance
from apps.finance.hrfinance_models import HRDisclosure, HRFinanceNeed, HRHandoffRecord

from .helpers import rev
from .hrfinance_helpers import capture, fixture


class HRDisclosureChat(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.f = fixture()

    def setUp(self):
        self.case = self.f['case']
        self.c = SimpleNamespace(pk=91, actor=self.f['finance'], case=self.case, case_id=self.case.pk,
                                 persona='chidi', scope='project')
        self.state = {}

    def say(self, text):
        self.assertTrue(chat.matches(text, self.state), text)
        reply = chat.handle(self.c, text, self.state, 'turn')
        self.assertNotIn('private-staff-001', reply.answer)
        encoded = json.dumps(reply.state, sort_keys=True)
        self.assertNotIn('private-staff-001', encoded)
        self.state = json.loads(encoded)
        self.assertTrue(chat.current(self.c, self.state), reply.answer)
        return reply

    def test_request_and_disclosure_still_require_hr_approval(self):
        need = self.f['config']['need']
        for text in ('Request HR disclosure', 'parallel-request', need['entity'], need['purpose'], need['as_of'], 'myself'):
            self.say(text)
        missing = self.say('employee_id = Match records')
        self.assertIn('effective_from', missing.answer)
        proposal = self.say(' | '.join(f'{key} = {why}' for key, why in need['justification'].items()))
        self.assertIn('Confirm HR handoff', proposal.suggestions, proposal.answer)
        self.assertFalse(HRFinanceNeed.objects.filter(case=self.case, reference='parallel-request').exists())
        receipt = self.say('Confirm HR handoff')
        row = HRFinanceNeed.objects.get(case=self.case, reference='parallel-request')
        self.assertEqual(row.payload, need)
        self.assertIn(f'Prepare HR disclosure for request #{row.pk}', receipt.suggestions)
        confirm = self.say(receipt.suggestions[0])
        self.assertIn('Confirm HR handoff', confirm.suggestions, confirm.answer)
        disclosure = self.say('Confirm HR handoff')
        contract = HRDisclosure.objects.get(need=row)
        self.assertFalse(contract.records.exists())
        status = self.say(disclosure.suggestions[0])
        self.assertIn('no current approval', status.answer)
        self.assertIn('No snapshot has arrived', status.answer)

    def test_receive_and_request_correction_without_disclosing_rows(self):
        snapshot = capture(self.f)
        view = self.say(f"Show HR disclosure #{self.f['contract'].pk}")
        self.assertIn(f'Snapshot #{snapshot.pk}', view.answer)
        for command, kind in [('Receive HR snapshot', 'receipt'), ('Request HR correction', 'correction')]:
            request = self.say(command)
            self.assertIn('Confirm HR handoff', request.suggestions, request.answer)
            records = HRHandoffRecord.objects.filter(snapshot=snapshot, actor=self.c.actor, kind=kind)
            self.assertFalse(records.exists())
            response = self.say('Confirm HR handoff')
            self.assertEqual(response.status, 'Recorded', response.answer)
            self.assertEqual(records.count(), 1)
        latest = self.say(f"Show HR disclosure #{self.f['contract'].pk}")
        self.assertIn('your receipt', latest.answer)
        self.assertIn('pending', latest.answer)

    def test_revoked_approval_invalidates_receipt_proposal(self):
        snapshot = capture(self.f)
        offer = self.say('Receive HR snapshot')
        self.assertIn('Confirm HR handoff', offer.suggestions, offer.answer)
        hrfinance.decide(self.f['hr'], self.case.pk, self.f['contract'].pk, 'revoke', 'revoke-in-test',
                         self.f['e']['hr_disclosure_decision'].pk, rev(self.case))
        self.assertFalse(chat.current(self.c, self.state))
        self.say('Confirm HR handoff')
        self.assertFalse(HRHandoffRecord.objects.filter(snapshot=snapshot, kind='receipt').exists())
