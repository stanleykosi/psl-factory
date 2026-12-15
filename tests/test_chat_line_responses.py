"""Client requests, remediation and independent milestone handoffs via the existing release line."""
from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.agents import chat_lines
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.pmo import go_live_replies
from apps.pmo.models import DeliveryDossier, GoLiveReplyIssue, Milestone
from apps.workflows import factory, factory_go_live
from apps.workflows.models import Outbox
from tests import test_factory_go_live as live
from tests import test_go_live_replies as replies
from tests.helpers import admit_department
from tests.test_chat_lines import ask, conversation
from tests.upload_helpers import pdf_data, stored_upload


class ClientReply(TestCase):
    def setUp(self):
        self.f = replies.delivered()
        self.room = conversation(self.f.actor, self.f.case, 'tola')

    def test_evidenced_request_for_changes_revised_inputs_and_new_review(self):
        f = self.f
        card = ask(self.room, f'Show go-live replies for work #{f.work.pk}')
        self.assertIn('Record go-live reply', card.suggestions, card.answer)
        choose = ask(self.room, 'Record go-live reply; outcome: changes requested; role: PM; responder: Sample client; '
                     'channel: email; reply time: now; note: Correct the incident reporting plan.', card)
        self.assertEqual(choose.upload_case_id, str(f.case.pk), choose.answer)
        proof = stored_upload(self, f.case, f.actor, 'response.pdf', pdf_data())
        proposal = ask(self.room, 'Reply attached', choose, files=[proof.pk])
        self.assertTrue(chat_lines.needs_worker(self.room, 'Confirm go-live reply', proposal.state), proposal.answer)
        self.assertEqual(go_live_replies.current_heads(f.d), [])
        saved = ask(self.room, 'Confirm go-live reply', proposal)
        self.assertEqual(saved.work_id, f.work.pk, saved.answer)
        actual = go_live_replies.current_heads(f.d)[0]
        self.assertEqual((actual.receipt_id, actual.evidence.kind), (f.receipt.pk, 'go_live_response'))
        corrected = f.evidence('incident_reporting', 'Synthetic revised plan with fallback incident contacts.')
        step = ask(self.room, 'Revise go-live report', saved)
        for key in ('checklist', 'incident_reporting', 'rollback'):
            self.assertEqual(step.state.get('asking'), key, step.answer)
            step = ask(self.room, 'Option 1', step)
        self.assertEqual(step.state['values']['incident_reporting'], corrected.pk)
        check = ask(self.room, 'Use the corrected fallback contact procedure.', step)
        self.assertIn('Confirm revised report', check.answer)
        moved = ask(self.room, 'Confirm revised report', check)
        self.assertEqual(moved.work_id, f.work.pk, moved.answer)
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        version = factory_go_live.document(f.work)
        self.assertEqual(version.number, 2)
        self.assertFalse(version.reviews.exists())

    def test_client_decline_link_and_distinct_release_candidate(self):
        f = self.f
        decline = replies.reply(f, 'declined')
        status = ask(self.room, f'Show go-live replies for work #{f.work.pk}')
        self.assertIn('Link go-live decline issue', status.suggestions, status.answer)
        check = ask(self.room, 'Link go-live decline issue; title: Resolve client decline; owner: '
                    + (f.actor.get_full_name() or f.actor.username) +
                    '; next action: Investigate the specific failure; note: Actual client declined this delivery.', status)
        if check.state.get('asking') == 'issue_id':
            check = ask(self.room, 'new', check)
        self.assertIn('Confirm issue link', check.answer)
        done = ask(self.room, 'Confirm issue link', check)
        self.assertEqual(done.work_id, f.work.pk, done.answer)
        self.assertTrue(GoLiveReplyIssue.objects.filter(reply=decline).exists())
        check = ask(self.room, 'Prepare new release candidate; reference: NEXT-CANDIDATE; '
                    'note: Remediate the exact declined release.', done)
        self.assertIn('Confirm new candidate', check.answer)
        saved = ask(self.room, 'Confirm new candidate', check)
        self.assertEqual(saved.work_id, f.work.pk, saved.answer)
        self.assertTrue(DeliveryDossier.objects.filter(case=f.case, declined_reply=decline,
                                                      candidate__reference='NEXT-CANDIDATE').exists())


class MilestoneHandoff(TestCase):
    def test_only_pmo_lead_can_confirm_and_complete_against_independent_proof(self):
        f = live.setup()
        factory.run_until_wait(f.work.pk)
        live.review(f)
        factory.run_until_wait(f.work.pk)
        live.accept(f)
        factory.run_until_wait(f.work.pk)
        owner = get_user_model().objects.create_user('milestone-proof-owner')
        Grant.objects.create(case=f.case, user=owner, action='evidence.add')
        proof = add_evidence(owner, f.case.pk, 'completion', 'Independent completion observation.', 'synthetic:completion')
        lead, member = admit_department(f.actor, f.case, 'pmo-lead', member=True)
        prompt = f'Complete go-live milestone for work #{f.work.pk}; name: Rollout; note: Checked delivery and independent proof.'
        denied = ask(conversation(member, f.case, 'tola'), prompt)
        self.assertNotIn('Confirm go-live milestone', denied.answer)
        room = conversation(lead, f.case, 'tola')
        choose = ask(room, prompt)
        self.assertIn('Completion evidence'.lower(), choose.answer.lower())
        check = ask(room, f'Independent completion evidence #{proof.pk}', choose)
        self.assertIn('Confirm go-live milestone', check.answer)
        self.assertFalse(Milestone.objects.filter(case=f.case).exists())
        done = ask(room, 'Confirm go-live milestone', check)
        self.assertEqual(done.work_id, f.work.pk, done.answer)
        milestone = Milestone.objects.get(case=f.case)
        self.assertEqual((milestone.evidence_id, milestone.completed_by_id), (proof.pk, lead.pk))
        self.assertTrue(Outbox.objects.filter(milestone=milestone, status='pending').exists())
