"""Existing response work can still request and review grounded answers. No retired intake is added."""
import os
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase

from apps.agents import chat_lines
from apps.agents.assistant_models import AssistantTurn
from apps.agents.rfp_answer_models import RFPAnswerSuggestion
from apps.core.factory_api import bid_requirements
from apps.identity.models import Grant
from apps.workflows import factory_rfp
from tests import test_rfp_answers
from tests.test_chat_lines import ask, conversation


@patch.dict(os.environ, {'OPENROUTER_MODEL': 'synthetic-model', 'OPENROUTER_API_KEY': 'synthetic'})
class Answers(TestCase):
    def setUp(self):
        self.data = test_rfp_answers.fixture()
        self.work = self.data['work']
        self.room = conversation(self.data['actor'], self.data['case'], 'tola')

    def test_separate_draft_turn_review_and_undo_then_role_revocation(self):
        self.assertNotIn(self.work.definition, chat_lines.catalogue('tola'))
        started = ask(self.room, 'Create an RFP response')
        self.assertEqual(started.work_id, self.work.pk, started.answer)
        self.assertIn('R1', started.answer)
        view = ask(self.room, 'Show bid answers')
        self.assertIn('R1', view.answer)
        self.assertIn('Suggest bid answer', view.suggestions)
        key = uuid4()
        AssistantTurn.objects.create(pk=key, conversation=self.room, question='Suggest bid answer',
                                     status='answered', answer='A draft was requested.')
        check = chat_lines.handle(self.room, 'Suggest bid answer; requirement: R1', view.state, str(key))
        self.assertIn('Confirm answer proposal', check.answer)
        saved = ask(self.room, 'Confirm answer proposal', check)
        self.assertEqual(saved.work_id, self.work.pk, saved.answer)
        suggestion = RFPAnswerSuggestion.objects.get(work=self.work)
        self.assertNotEqual(suggestion.turn_id, key)
        test_rfp_answers.answer(suggestion)
        read = ask(self.room, 'Review bid answer; requirement: R1', saved)
        self.assertIn('SAMPLE supported answer.', read.answer)
        edit = ask(self.room, 'Edit bid answer; requirement: R1; disposition: addressed; new answer: Approved scope wording.; '
                   'note: Keep customer commitments to this scope.', read)
        self.assertIn('Confirm bid answer', edit.answer)
        self.assertIn('Approved scope wording.', edit.answer)
        updated = ask(self.room, 'Confirm bid answer', edit)
        self.assertEqual(updated.work_id, self.work.pk, updated.answer)
        self.work.refresh_from_db()
        self.assertEqual(factory_rfp.inputs(self.work)['matrix'][0]['response'], 'Approved scope wording.')
        undo = ask(self.room, 'Undo bid answer', updated)
        self.assertIn('Confirm answer undo', undo.answer)
        done = ask(self.room, 'Confirm answer undo', undo)
        self.assertEqual(done.work_id, self.work.pk, done.answer)
        self.work.refresh_from_db()
        self.assertEqual(factory_rfp.inputs(self.work)['matrix'][0]['response'], 'Cited coverage')
        preview = ask(self.room, 'Show bid answers', done)
        Grant.objects.filter(user=self.room.actor, case=self.room.case, action='rfp.read').update(active=False)
        self.assertFalse(chat_lines.current(self.room, preview.state))

    def test_citations_use_retained_wording_only(self):
        quote = self.data['evidence']['requirements'].body
        prompt = f'Cite bid requirement for work #{self.work.pk}; requirement: R1; content: {quote}; page: 2'
        check = ask(self.room, prompt)
        self.assertIn('Confirm requirement citation', check.answer)
        self.assertFalse(bid_requirements.citation_data(self.work))
        saved = ask(self.room, 'Confirm requirement citation', check)
        self.assertEqual(saved.work_id, self.work.pk, saved.answer)
        self.assertEqual(bid_requirements.citation_data(self.work)['R1']['page'], 2)
        wrong = ask(self.room, 'Cite bid requirement; requirement: R2; content: Wording never supplied; page: 2', saved)
        refused = ask(self.room, 'Confirm requirement citation', wrong)
        self.assertEqual(refused.status, 'On hold', refused.answer)
        self.assertNotIn('R2', bid_requirements.citation_data(self.work))
