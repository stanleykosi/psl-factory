"""Project-level bid evidence and private replacement preserve assignment and source history."""
from unittest.mock import patch

from django.test import TestCase

from apps.agents import chat_lines
from apps.pmo import rfp
from apps.pmo.models import RFPAssignment
from tests import factory_rfp_helpers, test_replace_bid_document
from tests.test_chat_lines import ask, conversation
from tests.upload_helpers import pdf_data, stored_upload


class TeamInput(TestCase):
    def test_request_block_actual_reply_unknown_and_zero_are_separate(self):
        data = factory_rfp_helpers.configured(include_security=False)
        room = conversation(data['actor'], data['case'], 'tola')
        view = ask(room, 'Show bid team inputs')
        self.assertIn('Security · not requested', view.answer)
        request = ask(room, 'Record bid team request; team: Security; summary: Requested integration estimate.', view)
        self.assertIn('Confirm team request', request.answer)
        saved = ask(room, 'Confirm team request', request)
        self.assertEqual(saved.status, 'Recorded', saved.answer)
        hold = ask(room, 'Record blocked bid input; team: Security; summary: Awaiting architecture notes.', saved)
        held = ask(room, 'Confirm team block', hold)
        self.assertEqual(held.status, 'Recorded', held.answer)
        waiting = ask(room, 'Show bid team inputs', held)
        self.assertIn('Security · blocked', waiting.answer)
        upload = ask(room, 'Record bid team input; team: Security; responder: Security lead; received at: now; '
                     'summary: Reviewed the diagram; person days: unknown', waiting)
        self.assertEqual(upload.upload_case_id, str(room.case_id), upload.answer)
        proof = stored_upload(self, room.case, room.actor, 'team.pdf', pdf_data())
        proposal = ask(room, 'Here is the team response', upload, files=[proof.pk])
        self.assertIn('Confirm team input', proposal.answer)
        done = ask(room, 'Confirm team input', proposal)
        self.assertEqual(done.status, 'Recorded', done.answer)
        team = rfp.root(room.case).current_intake.contributions.filter(team='Security')
        self.assertIsNone(team.get().person_days)
        proof = data['evidence']['security_estimate']
        update = ask(room, 'Record bid team input; team: Security; responder: Security lead; received at: now; '
                     'summary: No further days; person days: 0; '
                     f'evidence: security estimate v{proof.version} #{proof.pk}', done)
        self.assertIn('Confirm team input', update.answer)
        current = ask(room, 'Confirm team input', update)
        self.assertEqual(current.status, 'Recorded', current.answer)
        self.assertEqual(team.count(), 2)
        self.assertEqual(team.latest('pk').person_days, 0)


class ReplaceBid(TestCase):
    Fixture = test_replace_bid_document.ReplaceBidDocumentTests
    setUp_organisation = Fixture.setUp_organisation
    setUp_assignment = Fixture.setUp_assignment
    url = Fixture.url
    read = Fixture.read
    send = Fixture.send
    draft = Fixture.draft
    review = Fixture.review
    in_force_rules = Fixture.in_force_rules
    fresh = Fixture.fresh
    post = Fixture.post
    listed = Fixture.listed
    setUp = Fixture.setUp
    current = Fixture.current

    def test_project_file_version_and_pm_held_until_checked_confirmation(self):
        room = conversation(self.pat, self.project, 'tola')
        current = ask(room, 'Show received bid document')
        self.assertIn('wrong.docx', current.answer)
        for phrase in ('Show bid progress', 'Download original file'):
            opened = ask(room, phrase, current)
            self.assertIn('wrong.docx', opened.answer)
            self.assertEqual(opened.links, current.links)
        self.assertIn('Replace bid document', current.suggestions)
        prompt = ask(room, 'Replace bid document; deadline: skip; reason: Corrected copy from the client.', current)
        self.assertEqual(prompt.upload_case_id, str(self.project.pk), prompt.answer)
        upload = stored_upload(self, self.project, room.actor, 'correct.docx',
                               test_replace_bid_document.docx('Actual corrected client copy').read())
        proposal = ask(room, 'Attached', prompt, files=[upload.pk])
        self.assertIn('Confirm bid replacement', proposal.answer)
        self.assertTrue(chat_lines.needs_worker(room, 'Confirm bid replacement', proposal.state))
        self.assertEqual(self.current(), self.bid)
        with patch('adapters.case_uploads.put'):
            saved = ask(room, 'Confirm bid replacement', proposal)
        self.assertEqual(saved.status, 'Recorded', saved.answer)
        self.assertFalse(chat_lines.current(room, proposal.state))
        self.assertNotEqual(self.current(), self.bid)
        self.assertTrue(RFPAssignment.objects.filter(intake=self.current(), pm=self.camala).exists())
        read = ask(room, 'Show received bid document', saved)
        self.assertIn('correct.docx', read.answer)
