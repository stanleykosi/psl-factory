"""An emergency can lead to ordinary work but does not authorise or close it."""
from django.test import TestCase

from apps.agents import chat_lines
from apps.identity.models import Grant
from apps.pmo import changes
from apps.pmo.models import (
    ChangeAuthorization, ChangeExecutionEvent, EmergencyFollowup, EmergencyFollowupCompletion,
    EmergencyRetrospectiveRecord,
)
from apps.workflows import factory_change
from apps.workflows.models import FactoryWork
from tests import test_commercial_changes as ordinary, test_factory_emergency as native
from tests.helpers import rev
from tests.test_chat_lines import ask, conversation


class OrdinaryFollowup(TestCase):
    def setUp(self):
        self.fx = fx = native.FactoryEmergencyTests()
        fx.setUp()
        self.proof = fx.evidence('change_request', 'Separately documented scope request')
        self.outcome = fx.outcome()
        fx.start_work(actual=self.outcome)
        self.room = conversation(fx.actor, fx.case, 'tola')

    def proposal(self):
        card = ask(self.room, f'Show emergency for work #{self.fx.work.pk}')
        self.assertIn('Show emergency follow-ups', card.suggestions, card.answer)
        tracker = ask(self.room, 'Show emergency follow-ups', card)
        self.assertIn('Add emergency follow-up', tracker.suggestions, tracker.answer)
        result = ask(self.room, 'Add emergency follow-up; reference: CR-001; category: Normal; module: API; '
                     'description: Implement a separate scope request; note: Customer asked for a further change; '
                     f'evidence: change request v{self.proof.version} #{self.proof.pk}', tracker)
        self.assertIn('Confirm emergency follow-up', result.answer)
        self.assertTrue(chat_lines.current(self.room, result.state))
        return result

    def create(self):
        proposal = self.proposal()
        guard = ask(self.room, 'yes', proposal)
        self.assertFalse(EmergencyFollowup.objects.exists())
        saved = ask(self.room, 'Confirm emergency follow-up', guard)
        self.assertEqual(saved.work_id, self.fx.work.pk, saved.answer)
        self.assertFalse(chat_lines.current(self.room, proposal.state))
        followup = EmergencyFollowup.objects.get()
        self.assertEqual(followup.outcome_id, self.outcome.pk)
        self.assertFalse(ChangeAuthorization.objects.exists())
        self.assertFalse(ChangeExecutionEvent.objects.exists())
        return followup, saved

    def test_revoked_authority_cannot_confirm(self):
        prompt = self.proposal()
        Grant.objects.filter(case=self.fx.case, user=self.fx.actor, action='emergency.followup').update(active=False)
        self.assertFalse(chat_lines.current(self.room, prompt.state))
        blocked = ask(self.room, 'Confirm emergency follow-up', prompt)
        self.assertEqual(blocked.status, 'Access required', blocked.answer)
        self.assertFalse(EmergencyFollowup.objects.exists())

    def test_link_new_revision_start_exact_ordinary_work_and_require_real_closure(self):
        fx = self.fx
        original, result = self.create()
        self.assertFalse(FactoryWork.objects.filter(definition=factory_change.DEFINITION).exists())
        revised = changes.log_change(fx.actor, fx.case.pk, 'CR-001', 'Normal', 'API', 'Updated ordinary scope',
                                     'The requester clarified the original scope', self.proof.pk, rev(fx.case))
        review = ask(self.room, 'Review emergency follow-up', result)
        self.assertIn('Link emergency follow-up revision', review.suggestions, review.answer)
        pending = ask(self.room, 'Link emergency follow-up revision; note: Checked the new request.', review)
        self.assertIn('Confirm follow-up revision', pending.answer)
        self.assertIn('Updated ordinary scope', pending.answer)
        linked = ask(self.room, 'Confirm follow-up revision', pending)
        self.assertEqual(linked.work_id, fx.work.pk, linked.answer)
        self.assertEqual(EmergencyFollowup.objects.get(supersedes=original).version_id, revised.pk)
        blocked = ask(self.room, 'Complete emergency follow-up', linked)
        self.assertEqual(blocked.status, 'On hold', blocked.answer)
        self.assertFalse(EmergencyFollowupCompletion.objects.exists())
        prepare = ask(self.room, 'Start emergency follow-up work', linked)
        self.assertIn('Confirm follow-up start', prepare.answer)
        self.assertFalse(FactoryWork.objects.filter(definition=factory_change.DEFINITION).exists())
        started = ask(self.room, 'Confirm follow-up start', prepare)
        self.assertTrue(started.work_id, started.answer)
        work = FactoryWork.objects.get(pk=started.work_id, definition=factory_change.DEFINITION)
        version, data = factory_change.source(work, fx.actor)
        self.assertEqual(version, revised)
        self.assertIsNone(data['inputs']['authorization_id'])
        self.assertFalse(ChangeAuthorization.objects.exists())

    def test_complete_against_exact_signed_ordinary_closure_only(self):
        from apps.pmo.change_execution import close_change
        from tests.change_signature_helpers import declaration_for
        from tests.signature_helpers import reaffirm_for
        fx = self.fx
        followup, result = self.create()
        ordinary.change_roles(fx.actor, fx.case, fx.e['policy_decision'])
        reaffirm_for(fx.actor, fx.case)
        for team in changes.CONTRIBUTORS:
            changes.assess_change(fx.actor, fx.case.pk, followup.version_id, team, False, False, False, self.proof.pk,
                                  'Assessed standalone scope', rev(fx.case), **ordinary.impact_fixture(team))
        for role in ('Product', 'Engineering'):
            changes.decide_change(fx.actor, fx.case.pk, followup.version_id, role, 'approve', self.proof.pk,
                                  'Reviewed separate change', rev(fx.case))
        auth = changes.authorize_change(fx.actor, fx.case.pk, followup.version_id, None, rev(fx.case))
        fx.t = fx.old_template
        setup = ordinary.ChangeExecutionTests
        template = setup.change_template(fx)
        setup.publish_change(fx, auth, template, 'notice')
        setup.ready(fx, auth)
        delivered = setup.publish_change(fx, auth, template, 'go_live')
        pm, client = fx.evidence('signature', 'PM review'), fx.evidence('signature', 'Client review')
        signed = close_change(fx.actor, fx.case.pk, auth.pk, delivered.pk, pm.pk, client.pk,
                              'Verified each signature against this closure', rev(fx.case),
                              attestation=declaration_for(fx.actor, auth, delivered, pm, client))
        proposal = ask(self.room, 'Complete emergency follow-up; note: Checked the ordinary signed closure.', result)
        self.assertIn('Confirm follow-up completion', proposal.answer)
        self.assertIn(f'Closure #{signed.pk}', proposal.answer)
        self.assertFalse(EmergencyFollowupCompletion.objects.exists())
        done = ask(self.room, 'Confirm follow-up completion', proposal)
        self.assertEqual(done.work_id, fx.work.pk, done.answer)
        self.assertEqual(EmergencyFollowupCompletion.objects.get(followup=followup).closure_id, signed.pk)
        self.assertFalse(EmergencyRetrospectiveRecord.objects.exists())
