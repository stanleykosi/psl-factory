"""PMO report corrections through the same services that prepare, review and publish."""
import json

from django.test import TestCase
from django.utils import timezone

from apps.agents import chat_lines
from apps.documents.models import Publication
from apps.identity.models import Grant
from apps.pmo import leadership_project_scope
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory_leadership as leadership, factory_reporting as weekly
from apps.workflows.models import WeeklyReportDraftVersion
from tests import test_factory_reporting as client, test_factory_leadership as internal
from tests.document_helpers import artifact
from tests.helpers import rev
from tests.test_chat_lines import ask, conversation


def returned(fixture):
    artifact(fixture.actor, fixture.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
             {'rules': [{'role': 'PMO Lead', 'actions': ['return']}]}, fixture.owner)
    work = fixture.start_work()
    fixture.advance()
    old = fixture.review('return')
    work.refresh_from_db()
    return work, old, chat(fixture)


def chat(fixture):
    Grant.objects.get_or_create(case=fixture.case, user=fixture.actor, action='agent.extract')
    return conversation(fixture.actor, fixture.case, 'tola')


class ReportCorrections(TestCase):
    def test_returned_weekly_report_saved_privately_and_then_submitted_for_review(self):
        fx = client.FactoryReportingTests()
        fx.setUp()
        work, old, room = returned(fx)
        card = ask(room, f'Show weekly sources for work #{work.pk}')
        self.assertIn('Save private weekly correction', card.suggestions, card.answer)
        choose = ask(room, 'Save private weekly correction', card)
        self.assertEqual(choose.state.get('asking'), 'sections', choose.answer)
        wording = ask(room, 'Next steps', choose)
        self.assertIn(fx.narrative['next_steps'], wording.answer)
        revised = 'The project owner will confirm acceptance evidence at the next meeting.'
        reason = ask(room, revised, wording)
        check = ask(room, 'Specify who has the next action.', reason)
        self.assertIn('Confirm private draft', check.answer)
        self.assertTrue(chat_lines.current(room, check.state))
        self.assertFalse(WeeklyReportDraftVersion.objects.filter(work=work).exists())
        saved = ask(room, 'Confirm private draft', check)
        self.assertIn('Submit saved weekly correction', saved.suggestions, saved.answer)
        self.assertFalse(chat_lines.current(room, check.state))
        work.refresh_from_db()
        self.assertEqual(weekly.document(work), old)
        proposal = ask(room, 'Submit saved weekly correction', saved)
        self.assertIn(revised, proposal.answer)
        self.assertIn('Confirm report correction', proposal.answer)
        confirm = ask(room, 'go ahead', proposal)
        self.assertIn('Confirm report correction', confirm.answer)
        sent = ask(room, 'Confirm report correction', confirm)
        self.assertEqual(sent.work_id, work.pk, sent.answer)
        self.assertTrue(WeeklyReportDraftVersion.objects.filter(submitted_work=work).exists())
        fx.advance()
        successor = weekly.document(work)
        self.assertIsNotNone(successor, work.finding)
        self.assertNotEqual(old, successor)
        self.assertIn(revised, str(successor.payload))
        self.assertTrue(old.reviews.filter(verdict='return').exists())
        self.assertFalse(Publication.objects.filter(factory_work=work).exists())

    def test_edit_multiple_leadership_sections_preserving_unknown_coverage_and_citations(self):
        fx = internal.FactoryLeadershipTests()
        fx.setUp()
        work, old, room = returned(fx)
        edited = ask(room, f'Edit leadership report for work #{work.pk}; sections: risks, performance; '
                     'risks text: Risks are not fully documented.; performance text: No performance record available.; '
                     'reason: Clarify coverage for reviewers.')
        self.assertIn('Confirm report correction', edited.answer)
        self.assertIn('Unknown', edited.answer)
        changed = ask(room, 'Change risks text to The selected records do not confirm every risk.', edited)
        self.assertIn('Confirm report correction', changed.answer)
        self.assertNotIn('Risks are not fully documented.', changed.answer)
        saved = ask(room, 'Confirm report correction', changed)
        self.assertEqual(saved.work_id, work.pk, saved.answer)
        self.assertFalse(chat_lines.current(room, edited.state))
        work.refresh_from_db()
        inputs = leadership.source(work, fx.actor, False)['inputs']
        new = json.loads(fx.case.evidence.get(pk=inputs['content_id']).body)['sections']
        before = json.loads(fx.content.body)['sections']
        before['risks']['text'] = 'The selected records do not confirm every risk.'
        before['performance']['text'] = 'No performance record available.'
        self.assertEqual(new, before)
        fx.advance()
        self.assertNotEqual(leadership.document(work), old)
        self.assertFalse(Publication.objects.filter(factory_work=work).exists())

    def test_automatic_coverage_uses_native_refresh_instead_of_accepting_new_text(self):
        fx = internal.FactoryLeadershipTests()
        fx.setUp()
        policy = draft_operator_policy(fx.actor, fx.case.pk, leadership_project_scope.COMPONENT,
                                       {'enabled': True}, fx.owner.pk, timezone.now())
        transition(fx.actor, policy.pk, 'validated')
        transition(fx.actor, policy.pk, 'active')
        selection = dict(fx.inputs, content_id=None, selections={key: [] for key in fx.selections},
                         scope={'domains': ['meetings', 'changes']})
        work = leadership.start(fx.actor, fx.case.pk, 'COVERAGE-CHAT-1', selection,
                                'Authorised project register', rev(fx.case))
        fx.work = work
        fx.advance()
        first = work.source_head_id
        room = chat(fx)
        automatic = ask(room, f'Edit leadership report for work #{work.pk}; risks text: Invented.')
        self.assertIn('Refresh leadership report', automatic.suggestions, automatic.answer)
        check = ask(room, 'Refresh leadership report; reason: Check the latest register.', automatic)
        self.assertIn('Confirm leadership refresh', check.answer)
        self.assertNotIn('Invented', check.answer)
        result = ask(room, 'Confirm leadership refresh', check)
        self.assertEqual(result.work_id, work.pk, result.answer)
        work.refresh_from_db()
        self.assertNotEqual(work.source_head_id, first)
        self.assertNotIn('Invented', work.source_head.body)
        self.assertFalse(Publication.objects.filter(factory_work=work).exists())
