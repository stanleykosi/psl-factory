"""PMO station journeys. Only external proposal completion is mocked."""
import os
from unittest.mock import patch

from django.test import TestCase

from apps.agents import chat_lines, sow_writer
from apps.pmo import commercial_stations as stations, proposal_discount
from tests import test_psl_sow, test_project_rates, test_proposal_discount
from tests.test_chat_lines import ask, conversation


class Costing(TestCase):
    make = test_psl_sow.PslLineTests.make
    run_line = test_psl_sow.PslLineTests.run_line
    proposal = test_psl_sow.PslLineTests.proposal

    def test_proposed_scope_edit_estimate_costed_split_and_real_pm_approval(self):
        f = self.make()
        self.run_line(f)
        room = conversation(f['actor'], f['case'], 'tola')
        work = f['work']
        packet = ask(room, f'Show costing for work #{work.pk}')
        self.assertIn('Draft scope', packet.suggestions, packet.answer)
        consent = ask(room, 'Draft scope', packet)
        self.assertIn('Confirm draft', consent.answer)
        self.assertTrue(chat_lines.needs_worker(room, 'Confirm draft', consent.state))
        generated = (test_psl_sow.SCOPE_REPLY, 'gen-1', 'test/model')
        with (patch.dict(os.environ, {'OPENROUTER_MODEL': 'test/model'}),
              patch.object(sow_writer.openrouter, 'completion', return_value=generated) as call):
            read = ask(room, 'Confirm draft', consent)
            self.assertIn('Confirm scope', read.answer)
            self.assertFalse(stations.current_scope(f['case']))
            change = ask(room, 'Change exclusions to Real-money trading', read)
            self.assertIn('Real-money trading', change.answer)
            self.assertNotIn('Native iOS', change.answer)
            self.assertTrue(chat_lines.current(room, change.state))
            scope = ask(room, 'Confirm scope', change)
            self.assertEqual(call.call_count, 1)
        self.assertEqual(scope.work_id, work.pk, scope.answer)
        self.assertEqual(stations.current_scope(f['case']).payload['source_ids'], [])
        self.run_line(f)
        requested = ask(room, 'Record estimates', scope)
        self.assertEqual(requested.state.get('asking'), 'roles', requested.answer)
        figures = ask(room, 'Developer: 2 x 10\nQA: 1 x 2', requested)
        self.assertEqual(figures.state.get('asking'), 'running_costs', figures.answer)
        invalid = ask(room, 'I do not know', figures)
        self.assertEqual(invalid.state.get('asking'), 'running_costs', invalid.answer)
        milestones = ask(room, 'All zero', invalid)
        self.assertEqual(milestones.state.get('asking'), 'milestones', milestones.answer)
        result = ask(room, 'Design: 1–3\nBuild: 4–12', milestones)
        self.assertIn('Confirm estimates', result.answer)
        edit = ask(room, 'Change estimates to PM / BA: 1 x 100\nDeveloper: 2 x 41\nUI/UX: 1 x 25\n'
                          'QA: 1 x 30\nInfrastructure: 1 x 5', result)
        self.assertIn('2 × 41', edit.answer)
        confirm = ask(room, 'Confirm estimates', edit)
        self.assertEqual(confirm.work_id, work.pk, confirm.answer)
        self.assertEqual(stations.current_estimates(f['case']).payload['roles'][1]['total_days'], '82')
        self.run_line(f)
        revision = self.proposal(f)
        self.assertIsNotNone(revision, work.finding)
        choose = ask(room, 'Record billing split', confirm)
        self.assertEqual(choose.state.get('asking'), 'billing_stages', choose.answer)
        pricing = ask(room, 'Upfront: 30%: Signing\nCompletion: 70%: Go-live', choose)
        self.assertEqual(pricing.state.get('asking'), 'price_level', pricing.answer)
        confirm = ask(room, 'Standard', pricing)
        self.assertIn('Confirm billing split', confirm.answer)
        receipt = ask(room, 'Confirm billing split', confirm)
        self.assertEqual(receipt.work_id, work.pk, receipt.answer)
        self.assertEqual(stations.current_split(revision).payload['billing_stages'][1]['percent'], '70')
        self.run_line(f)
        decision = ask(room, 'Approve proposal; note: Checked the effort and split', receipt)
        self.assertEqual(decision.state.get('asking'), 'confirm', decision.answer)
        self.assertFalse(revision.decisions.exists())
        approved = ask(room, 'Confirm approval', decision)
        self.assertEqual(approved.work_id, work.pk, approved.answer)
        self.assertEqual(revision.decisions.get().role, 'PM')

        # The fixture has several role assignments. Chidi still cannot act as PMO or CEO.
        from apps.workflows import factory_commercial
        finance = conversation(f['actor'], f['case'], 'chidi')
        early = ask(finance, f'Approve proposal for work #{work.pk}')
        self.assertEqual(early.status, 'On hold', early.answer)
        self.assertEqual(revision.decisions.count(), 1)
        work.refresh_from_db()
        factory_commercial.decide(f['actor'], work.pk, work.revision, 'commercial', 'PMO Lead',
                                  'approve', 0, 'Reviewed the scope and billing')
        read = ask(finance, 'Review commercial proposals')
        self.assertIn('Client price', read.answer)
        self.assertIn('Billing split', read.answer)
        self.assertIn('Approve', read.suggestions)
        preview = ask(finance, 'Approve; note: Reviewed the project price against its split', read)
        self.assertIn('Deciding as · Finance', preview.answer)
        self.assertIn('Confirm approval', preview.answer)
        self.assertTrue(chat_lines.current(finance, preview.state))
        recorded = ask(finance, 'Confirm approval', preview)
        self.assertEqual(recorded.work_id, work.pk, recorded.answer)
        self.assertTrue(revision.decisions.filter(role='Finance', verdict='approve').exists())
        next_step = ask(finance, 'Show costing', recorded)
        self.assertNotIn('Approve', next_step.suggestions)
        self.assertFalse(revision.decisions.filter(role='CEO').exists())


class Pricing(TestCase):
    make = test_project_rates.ProjectRateTests.make

    def test_request_and_withdraw_a_rate_without_making_the_decision(self):
        f = self.make()
        room = conversation(f['actor'], f['case'], 'tola')
        preview = ask(room, 'Show project rates')
        self.assertIn('Request project rate', preview.suggestions, preview.answer)
        proof = ask(room, 'Request project rate; role: Developer; amount: 2500000; reason: Specialist contractor', preview)
        self.assertEqual(proof.upload_case_id, str(f['case'].pk), proof.answer)
        doc = test_proposal_discount.upload(f, name='quote.pdf')
        proposal = ask(room, 'The quote', proof, files=[doc])
        self.assertEqual(proposal.state.get('asking'), 'confirm', proposal.answer)
        receipt = ask(room, 'Confirm rate request', proposal)
        self.assertEqual(receipt.work_id, f['work'].pk, receipt.answer)
        preview = ask(room, 'Show project rates', receipt)
        self.assertIn('Withdraw rate request', preview.suggestions)
        self.assertNotIn('Approve rate request', preview.suggestions)
        withdraw = ask(room, 'Withdraw rate request; note: Estimate changed', preview)
        self.assertIn('Confirm withdraw rate', withdraw.answer)
        result = ask(room, 'Confirm withdraw rate', withdraw)
        self.assertEqual(result.work_id, f['work'].pk, result.answer)
        self.assertNotIn('Withdraw rate request', ask(room, 'Show project rates', result).suggestions)

    def test_discount_preserves_client_request_and_shows_floor_check(self):
        f = test_proposal_discount.ProposalDiscountTests.make(self)
        room = conversation(f['actor'], f['case'], 'tola')
        proof = ask(room, 'Record client discount; kind: percent; amount: 10; reason: Client requested a discount')
        self.assertEqual(proof.upload_case_id, str(f['case'].pk), proof.answer)
        doc = test_proposal_discount.upload(f)
        confirmation = ask(room, 'Here is the request', proof, files=[doc])
        self.assertIn('Below floor', confirmation.answer)
        self.assertIsNone(proposal_discount.current(f['revision']))
        receipt = ask(room, 'Confirm discount', confirmation)
        self.assertEqual(receipt.work_id, f['work'].pk, receipt.answer)
        self.assertEqual(proposal_discount.below_floor_status(proposal_discount.current(f['revision'])), 'waiting')


class Emergency(TestCase):
    def make(self):
        from tests.test_factory_emergency import FactoryEmergencyTests
        fx = FactoryEmergencyTests()
        fx.setUp()
        fx.policies('coexist')
        fx.glpi()
        fx.start_work()
        return fx, conversation(fx.actor, fx.case, 'tola')

    def test_separate_human_decisions_implementation_review_and_reconciliation(self):
        from django.utils import timezone
        from apps.pmo.models import EmergencyAuthorization, EmergencyOutcome, EmergencyRetrospectiveRecord
        fx, room = self.make()
        card = ask(room, f'Show emergency for work #{fx.work.pk}')
        self.assertIn('Approve emergency request', card.suggestions, card.answer)
        self.assertNotIn('Authorise emergency', card.suggestions)
        for role in ('Incident Lead', 'Engineering Lead', 'CTO'):
            proposal = ask(room, f'Approve emergency request; role: {role}; evidence: my note; note: Reviewed the service impact', card)
            self.assertIn('Confirm approval', proposal.answer)
            self.assertTrue(chat_lines.current(room, proposal.state))
            self.assertFalse(fx.profile.decisions.filter(role=role).exists())
            card = ask(room, 'Confirm approval', proposal)
            self.assertEqual(card.work_id, fx.work.pk, card.answer)
            self.assertEqual(fx.profile.decisions.get(role=role).verdict, 'approve')
        self.assertFalse(EmergencyAuthorization.objects.exists())
        proposal = ask(room, 'Authorise emergency', card)
        self.assertIn('Confirm emergency authorisation', proposal.answer)
        card = ask(room, 'Confirm emergency authorisation', proposal)
        self.assertEqual(card.work_id, fx.work.pk, card.answer)
        self.assertTrue(EmergencyAuthorization.objects.exists())
        self.assertFalse(EmergencyOutcome.objects.exists())
        now = timezone.now().isoformat()
        proposal = ask(room, f'Record emergency outcome; implemented at: {now}; customers affected: unknown; '
                             'side effects: Reduced throughput; evidence: change implementation; note: Rollback completed', card)
        self.assertIn('Confirm outcome', proposal.answer)
        card = ask(room, 'Confirm outcome', proposal)
        self.assertEqual(card.work_id, fx.work.pk, card.answer)
        outcome = EmergencyOutcome.objects.get()
        self.assertIsNone(outcome.customers_affected)
        self.assertEqual(outcome.side_effects, 'Reduced throughput')
        fx.clocks()
        proposal = ask(room, 'Record emergency review; evidence: post implementation review; note: Read the incident log', card)
        self.assertIn('Confirm review', proposal.answer)
        card = ask(room, 'Confirm review', proposal)
        self.assertEqual(card.work_id, fx.work.pk, card.answer)
        for role in ('Product', 'Engineering Lead'):
            proposal = ask(room, f'Approve retrospective; role: {role}; evidence: my note; note: Verified the recovery', card)
            self.assertIn('Confirm approval', proposal.answer)
            card = ask(room, 'Confirm approval', proposal)
            self.assertEqual(card.work_id, fx.work.pk, card.answer)
        proposal = ask(room, 'Reconcile retrospective', card)
        self.assertIn('Confirm retrospective', proposal.answer)
        card = ask(room, 'Confirm retrospective', proposal)
        self.assertEqual(card.work_id, fx.work.pk, card.answer)
        self.assertEqual(EmergencyRetrospectiveRecord.objects.get().outcome_id, outcome.pk)
        fx.advance()
        card = ask(room, 'Show emergency report', card)
        self.assertTrue(any(link['download'] for link in card.links), card.answer)
        proposal = ask(room, 'Approve emergency report; note: Verified this exact emergency report', card)
        self.assertIn('Confirm approval', proposal.answer)
        card = ask(room, 'Confirm approval', proposal)
        self.assertEqual(card.work_id, fx.work.pk, card.answer)
        fx.advance()
        self.assertEqual(fx.work.status, 'verified', fx.work.finding)

    def test_unapproved_past_implementation_can_be_reported_but_never_authorised_retroactively(self):
        from apps.pmo.models import EmergencyAuthorization, EmergencyOutcome
        fx, room = self.make()
        proposal = ask(room, f'Record emergency outcome for work #{fx.work.pk}; implemented at: yesterday 9am; '
                             'customers affected: 0; side effects: None; evidence: my note; note: Recorded late')
        self.assertIn('Confirm outcome', proposal.answer)
        card = ask(room, 'Confirm outcome', proposal)
        self.assertEqual(card.work_id, fx.work.pk, card.answer)
        self.assertEqual(EmergencyOutcome.objects.get().customers_affected, 0)
        self.assertNotIn('Authorise emergency', ask(room, 'Show emergency', card).suggestions)
        self.assertNotIn('Confirm emergency authorisation', ask(room, 'Authorise emergency', card).answer)
        self.assertFalse(EmergencyAuthorization.objects.exists())


class Change(TestCase):
    def setUp(self):
        from tests.test_factory_change import FactoryChangeTests
        self.fx = FactoryChangeTests()
        self.fx.setUp()
        self.fx.start()
        self.room = conversation(self.fx.actor, self.fx.case, 'tola')
        self.card = ask(self.room, f'Show change impact for work #{self.fx.work.pk}')
        self.assertIn('Assess change', self.card.suggestions, self.card.answer)

    def execute(self, request, phrase):
        proposal = ask(self.room, request, self.card)
        self.assertIn(phrase, proposal.answer)
        self.assertTrue(chat_lines.current(self.room, proposal.state))
        self.card = ask(self.room, phrase, proposal)
        self.assertEqual(self.card.work_id, self.fx.work.pk, self.card.answer)

    def test_owner_impact_exact_decisions_notice_delivery_execution_and_signed_closure(self):
        from django.utils import timezone
        from apps.core.services import add_evidence
        from apps.pmo.models import ChangeAuthorization, ChangeClosure
        from apps.workflows import factory_change
        fx = self.fx
        for name in ('Engineering', 'Infra', 'QA', 'Security'):
            self.execute(f'Assess change; contributor: {name}; cost impact: no; timeline impact: no; client facing: no; '
                         'scope items: CR-001/item-1; discipline: Additional testing; timeline: Within the current plan; '
                         'cost resource: Existing team; risk: Small; dependency: QA review; effort: 2.5; '
                         'evidence: change request; production impact: no; note: Assessed the change', 'Confirm assessment')
        self.assertEqual(fx.cv.assessments.count(), 4)
        self.assertEqual(fx.cv.assessments.get(contributor='QA').impact_details['effort_person_days'], '2.5')
        for role in ('Product', 'Engineering'):
            self.execute(f'Approve change; role: {role}; evidence: change request; note: Reviewed impacts from all four teams',
                         'Confirm approval')
        self.assertFalse(ChangeAuthorization.objects.exists())
        self.execute('Authorise change', 'Confirm change authorisation')
        auth = ChangeAuthorization.objects.get()
        self.execute('Use change authorisation; reason: Current authorisation has all impact records', 'Confirm selection')
        fx.advance()
        self.execute('Approve change notice; note: Checked the exact client notice', 'Confirm approval')
        fx.advance()
        self.assertEqual(factory_change.report(fx.work)['stage'], 'execution')
        for kind, source in [('Updated plan', 'plan'), ('Implementation', 'change_implementation'),
                             ('Testing validated', 'change_validation'), ('Documentation updated', 'document')]:
            proof = add_evidence(fx.actor, fx.case.pk, source, 'Synthetic ' + kind, 'synthetic:chat')
            self.execute(f'Record change execution; kind: {kind}; evidence: {source} v{proof.version} #{proof.pk}; '
                         'scope items: CR-001/item-1; note: Verified with the responsible team', 'Confirm execution evidence')
        self.assertEqual(auth.execution.count(), 4)
        fx.advance()
        self.execute('Approve change document; note: Reviewed exact go-live document', 'Confirm approval')
        fx.advance()
        pm = add_evidence(fx.actor, fx.case.pk, 'signature', 'Synthetic PM proof', 'synthetic:PM')
        client = add_evidence(fx.actor, fx.case.pk, 'signature', 'Synthetic client proof', 'synthetic:client')
        stamp = timezone.now().isoformat()
        self.execute(f'Record change closure; pm evidence: signature v{pm.version} #{pm.pk}; '
                     f'client evidence: signature v{client.version} #{client.pk}; '
                     f'pm signature: synthetic|receipt|PM-proof|1|PM|{stamp}; '
                     f'client signature: synthetic|receipt|client-proof|1|client|{stamp}; '
                     'note: Checked both signed proofs against the delivered report', 'Confirm signed closure')
        self.assertEqual(ChangeClosure.objects.get().authorization_id, auth.pk)
        fx.advance()
        self.assertEqual(fx.work.status, 'verified', fx.work.finding)
        self.assertFalse(factory_change.verify(fx.work)['deployment_authorized'])

    def test_unconfirmed_owner_impact_is_not_no_and_blocks_decision(self):
        self.execute('Assess change; contributor: QA; cost impact: unknown; timeline impact: no; client facing: no; '
                     'discipline: Unknown; timeline: Unchanged; cost resource: Unknown; risk: Unknown; dependency: Unknown; '
                     'effort: unknown; evidence: change request; note: Waiting for estimate', 'Confirm assessment')
        self.assertIsNone(self.fx.cv.assessments.get().cost_impact)
        self.assertNotIn('Approve change', ask(self.room, 'Show change impact', self.card).suggestions)
        blocked = ask(self.room, 'Approve change', self.card)
        self.assertEqual(blocked.status, 'On hold')
        self.assertFalse(self.fx.cv.decisions.exists())


class PostRelease(TestCase):
    def test_record_actual_release_and_preserve_unknown_metric(self):
        from apps.pmo.models import DeliverySource
        from tests.test_factory_hypercare import setup
        fx = setup()
        readiness = fx.ready()
        room = conversation(fx.actor, fx.case, 'tola')
        proof = fx.e['completion']
        proposal = ask(room, f'Record actual release for work #{fx.work.pk}; readiness: Readiness record #{readiness.pk}; '
                             f'evidence: completion v{proof.version} #{proof.pk}; released at: now; reference: INFRA-123; '
                             'environment: production; note: Observed the completed release')
        self.assertIn('Confirm actual release', proposal.answer)
        self.assertFalse(fx.d.records.filter(kind='release_outcome').exists())
        record = ask(room, 'Confirm actual release', proposal)
        self.assertEqual(record.work_id, fx.work.pk, record.answer)
        self.assertFalse(fx.d.records.get(kind='release_outcome').snapshot['deployment_dispatched'])
        fx.criteria()
        proposal = ask(room, 'Record stability observation; owner: Engineering; observed at: now; reference: Monitoring-1; '
                             'confirmed: unknown; metrics: errors=unknown; evidence: this observation; verify sample: no', record)
        self.assertIn('Confirm observation', proposal.answer)
        self.assertTrue(chat_lines.current(room, proposal.state))
        record = ask(room, 'Confirm observation', proposal)
        self.assertEqual(record.work_id, fx.work.pk, record.answer)
        source = DeliverySource.objects.get(dossier=fx.d, kind='hypercare_engineering')
        self.assertIsNone(source.payload['metrics']['errors']['value'])
        self.assertIsNone(source.payload['confirmed'])

    def test_current_metrics_and_explicit_sample_verification_qualify_stability(self):
        from apps.workflows import factory
        from tests.test_factory_hypercare import setup
        fx = setup()
        fx.accepted()
        fx.criteria()
        room = conversation(fx.actor, fx.case, 'tola')
        card = ask(room, f'Show stability for work #{fx.work.pk}')
        self.assertIn('Record stability observation', card.suggestions, card.answer)
        for name, metric in [('Engineering', 'errors=0'), ('Infrastructure', 'availability=100')]:
            proposal = ask(room, f'Record stability observation; owner: {name}; observed at: now; reference: Monitoring-{name}; '
                                 f'confirmed: yes; metrics: {metric}; evidence: this observation; verify sample: yes', card)
            self.assertIn('Confirm observation', proposal.answer)
            card = ask(room, 'Confirm observation', proposal)
            self.assertEqual(card.work_id, fx.work.pk, card.answer)
        factory.run_until_wait(fx.work.pk)
        card = ask(room, 'Show stability', card)
        self.assertEqual(card.status, 'Verified', card.answer)

    def test_controlled_go_live_review_then_two_distinct_signed_proofs(self):
        from django.utils import timezone
        from apps.workflows import factory
        from tests.test_factory_go_live import setup
        fx = setup()
        room = conversation(fx.actor, fx.case, 'tola')
        factory.run_until_wait(fx.work.pk)
        card = ask(room, f'Show go-live report for work #{fx.work.pk}')
        self.assertIn('Approve go-live report', card.suggestions, card.answer)
        proposal = ask(room, 'Approve go-live report; note: Verified the release and incident checklist', card)
        self.assertIn('Confirm approval', proposal.answer)
        self.assertTrue(chat_lines.current(room, proposal.state))
        card = ask(room, 'Confirm approval', proposal)
        self.assertEqual(card.work_id, fx.work.pk, card.answer)
        factory.run_until_wait(fx.work.pk)
        pm = fx.evidence('signature', 'Synthetic PM proof')
        client = fx.evidence('signature', 'Synthetic client proof')
        stamp = timezone.now().isoformat()
        proposal = ask(room, f'Record go-live acceptance; pm evidence: signature v{pm.version} #{pm.pk}; '
                             f'client evidence: signature v{client.version} #{client.pk}; '
                             f'pm signature: synthetic|receipt|PM-proof|1|PM|{stamp}; '
                             f'client signature: synthetic|receipt|client-proof|1|client|{stamp}; '
                             'note: Checked both signatures against the delivered report', card)
        self.assertIn('Confirm acceptance', proposal.answer)
        card = ask(room, 'Confirm acceptance', proposal)
        self.assertEqual(card.work_id, fx.work.pk, card.answer)
        factory.run_until_wait(fx.work.pk)
        fx.work.refresh_from_db()
        self.assertEqual(fx.work.status, 'verified', fx.work.finding)


class Closure(TestCase):
    def test_returned_report_needs_successor_review_and_independent_closure(self):
        from apps.workflows import factory, factory_closure
        from tests.document_helpers import artifact
        from tests.test_factory_closure import setup
        fx = setup(review=True)
        artifact(fx.actor, fx.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1', {
            'rules': [{'role': 'PMO Lead', 'actions': ['return', 'reject']},
                      {'role': 'Head of PMO', 'actions': ['return', 'reject']}]}, fx.e['policy_decision'])
        room = conversation(fx.actor, fx.case, 'tola')

        def step(previous, prompt, confirm):
            proposal = ask(room, prompt, previous)
            self.assertIn(confirm, proposal.answer)
            self.assertTrue(chat_lines.current(room, proposal.state))
            result = ask(room, confirm, proposal)
            self.assertEqual(result.work_id, fx.work.pk, result.answer)
            return result

        factory.run_until_wait(fx.work.pk)
        card = ask(room, f'Show closure checklist for work #{fx.work.pk}')
        self.assertIn('Approve closure report', card.suggestions, card.answer)
        self.assertNotIn('Approve project closure', card.suggestions)
        reviewed = step(card, 'Approve closure report; note: Checked the report against the release', 'Confirm approval')
        returned = step(reviewed, 'Return project closure; evidence: my note; note: Include resolution of open items', 'Confirm return')
        self.assertNotIn('Approve project closure', ask(room, 'Show closure checklist', returned).suggestions)
        revised = step(returned, 'Replace closure report; report text: Updated report with the open issue resolutions; '
                                 'source reference: PM-R2; reason: Added the missing resolutions', 'Confirm closure correction')
        self.assertFalse(chat_lines.current(room, card.state))
        factory.run_until_wait(fx.work.pk)
        reviewed = step(revised, 'Approve closure report; note: Checked the updated source', 'Confirm approval')
        step(reviewed, 'Approve project closure; evidence: my note; note: All open items accounted for', 'Confirm approval')
        self.assertFalse(fx.d.records.filter(kind='closure').exists())
        factory.run_until_wait(fx.work.pk)
        fx.work.refresh_from_db()
        self.assertEqual(fx.work.status, 'verified', fx.work.finding)
        self.assertFalse(factory_closure.verify(fx.work)['debt_waived'])
        self.assertEqual(fx.d.records.filter(kind='closure_decision').count(), 2)

    def test_finance_attests_actual_notifications_separately_from_closure(self):
        from apps.pmo.services import complete_milestone
        from apps.workflows.services import run_once
        from tests.helpers import rev
        from tests.test_delivery import DeliveryFixture
        fx = DeliveryFixture()
        fx.setup_delivery()
        milestone = complete_milestone(fx.actor, fx.case.pk, 'Testing', fx.e['completion'].pk, rev(fx.case))
        room = conversation(fx.actor, fx.case, 'chidi')
        pending = ask(room, 'Check milestone inventory')
        self.assertNotIn('Confirm milestone inventory', pending.suggestions)
        self.assertTrue(run_once())
        ready = ask(room, 'Check milestone inventory')
        self.assertIn('Confirm milestone inventory', ready.suggestions, ready.answer)
        self.assertIn(f'Milestone #{milestone.pk}', ready.answer)
        proposal = ask(room, 'Confirm milestone inventory; evidence: my note; note: Verified all received notifications', ready)
        self.assertIn('Confirm complete inventory', proposal.answer)
        self.assertTrue(chat_lines.current(room, proposal.state))
        invalid = ask(room, 'yes', proposal)
        self.assertFalse(fx.d.records.filter(kind='finance_confirmation').exists())
        saved = ask(room, 'Confirm complete inventory', invalid)
        self.assertEqual(saved.status, 'Recorded', saved.answer)
        self.assertEqual(fx.d.records.filter(kind='finance_confirmation').count(), 1)
        self.assertFalse(fx.d.records.filter(kind='closure').exists())


class Archive(TestCase):
    def test_archive_confirms_missing_before_retry_then_checks_all_receipts(self):
        from apps.pmo import archive_transfer
        from apps.pmo.models import ArchiveCopyJob
        from apps.workflows import factory
        from tests.test_project_archive_files import configured, MissingCopyResponse
        fx = configured()
        room = conversation(fx.actor, fx.case, 'tola')
        card = ask(room, f'Show archive files for work #{fx.work.pk}')
        self.assertIn('Reserve archive files', card.suggestions, card.answer)
        proposal = ask(room, 'Reserve archive files', card)
        if proposal.state.get('asking') == 'extras':
            proposal = ask(room, 'Skip', proposal)
        self.assertIn('Confirm archive copies', proposal.answer)
        self.assertTrue(chat_lines.current(room, proposal.state))
        self.assertFalse(fx.work.file_archives.exists())
        card = ask(room, 'Confirm archive copies', proposal)
        self.assertEqual(card.work_id, fx.work.pk, card.answer)
        jobs = ArchiveCopyJob.objects.filter(file__plan=fx.work.file_archives.get())
        self.assertEqual(jobs.count(), 3)
        original = jobs.first()
        archive_transfer.run_once(original.pk, adapter=MissingCopyResponse())
        card = ask(room, 'Show archive files', card)
        self.assertIn('Look up archive copy', card.suggestions, card.answer)
        self.assertNotIn('Retry missing archive copy', card.suggestions)
        lookup = ask(room, 'Look up archive copy', card)
        self.assertIn('Confirm archive lookup', lookup.answer)
        self.assertTrue(chat_lines.needs_worker(room, 'Confirm archive lookup', lookup.state))
        card = ask(room, 'Confirm archive lookup', lookup)
        self.assertEqual(card.work_id, fx.work.pk, card.answer)
        original.refresh_from_db()
        self.assertEqual(original.status, 'missing')
        retry = ask(room, 'Retry missing archive copy', card)
        self.assertIn('Confirm archive retry', retry.answer)
        card = ask(room, 'Confirm archive retry', retry)
        self.assertEqual(card.work_id, fx.work.pk, card.answer)
        for job in jobs:
            archive_transfer.run_once(job.pk)
        factory.run_until_wait(fx.work.pk)
        current = ask(room, 'Show archive files', card)
        self.assertEqual(current.status, 'Copies verified', current.answer)


class ReleaseRegister(TestCase):
    def test_owned_delivery_record_and_gate_require_separate_verifications(self):
        from tests.test_factory_delivery import setup

        f = setup()
        room = conversation(f.actor, f.case, 'tola')
        proof = f.e['requirements']
        for name, kind, reference, source in (
                ('delivery source', 'technical design', 'ENG-10', f.d.sources),
                ('gate evidence', 'QA exit', 'QA-25', f.d.candidate.gates)):
            proposal = ask(room, f'Record {name} for work #{f.work.pk}; kind: {kind}; reference: {reference}; '
                                 f'evidence: requirements v{proof.version} #{proof.pk}')
            self.assertIn('Confirm release record', proposal.answer)
            self.assertTrue(chat_lines.current(room, proposal.state))
            self.assertFalse(source.filter(external_ref=reference).exists())
            capture = ask(room, 'Confirm release record', proposal)
            self.assertEqual(capture.work_id, f.work.pk, capture.answer)
            row = source.get(external_ref=reference)
            self.assertFalse(row.verifications.exists())
            check = ask(room, f'Verify {name}; record: {reference}', capture)
            self.assertIn('Confirm release record', check.answer)
            self.assertTrue(chat_lines.current(room, check.state))
            self.assertTrue(chat_lines.needs_worker(room, 'Confirm release record', check.state))
            verified = ask(room, 'Confirm release record', check)
            self.assertEqual(verified.work_id, f.work.pk, verified.answer)
            self.assertEqual(row.verifications.count(), 1)
        self.assertFalse(f.d.records.filter(kind__in=('release_ready', 'release_outcome')).exists())

    def test_readiness_then_record_already_observed_release(self):
        from django.utils import timezone
        from tests.test_factory_delivery import setup, release_sources
        from apps.pmo.delivery import valid_release

        f = setup()
        release_sources(f)
        room = conversation(f.actor, f.case, 'tola')
        proof = f.e['requirements']
        panel = ask(room, f'Show release checks for work #{f.work.pk}')
        self.assertIn('Prepare release readiness', panel.suggestions, panel.answer)
        preview = ask(room, 'Prepare release readiness', panel)
        self.assertIn('Confirm release record', preview.answer)
        ready = ask(room, 'Confirm release record', preview)
        self.assertEqual(ready.work_id, f.work.pk, ready.answer)
        record = f.d.records.get(kind='release_ready')
        observation = ask(room, f'Record release observation; readiness: Readiness record #{record.pk}; '
                                f'released at: {timezone.now().isoformat()}; reference: INFRA-1; '
                                f'evidence: requirements v{proof.version} #{proof.pk}; '
                                'environment: synthetic; note: Observed the deployment', ready)
        self.assertIn('Confirm release record', observation.answer)
        self.assertFalse(f.d.records.filter(kind='release_outcome').exists())
        logged = ask(room, 'Confirm release record', observation)
        self.assertEqual(logged.work_id, f.work.pk, logged.answer)
        self.assertEqual(valid_release(f.d).pk, f.d.records.get(kind='release_outcome').pk)


class IssueRegister(TestCase):
    def setUp(self):
        from tests.test_issues import IssueTests
        self.fixture = IssueTests()
        self.fixture.setUp()

    def allow_reopening(self):
        from tests.document_helpers import artifact
        f = self.fixture
        artifact(f.a, f.c, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'PM', 'actions': ['reopen']}]}, f.e['policy_decision'])

    def test_both_closure_log_roles_and_configured_reopening_in_chat(self):
        from apps.workflows import factory_issues
        from apps.pmo.models import Issue, IssueClosureEntry
        from tests.helpers import rev
        f = self.fixture
        opened = f.issue()
        work = factory_issues.start(f.a, f.c.pk, 'CHAT-ISSUE', opened.issue_id, rev(f.c))
        f.step(f.step(opened, 'acknowledge'), 'resolve', fix_id=f.fix.pk, root_cause_id=f.rca.pk)
        room = conversation(f.a, f.c, 'tola')
        view = ask(room, f'Show issue details for work #{work.pk}')
        self.assertIn('Record issue closure', view.suggestions, view.answer)
        for role, expected in [('QA', 'Resolved'), ('PM', 'Closed')]:
            prompt = ask(room, f'Record {role} issue closure; evidence: resolution; note: Reviewed the actual fix', view)
            self.assertIn('Confirm closure entry', prompt.answer)
            self.assertIn(role, prompt.answer)
            self.assertTrue(chat_lines.current(room, prompt.state))
            refused = ask(room, 'yes', prompt)
            self.assertIn('Confirm closure entry', refused.answer)
            view = ask(room, 'Confirm closure entry', refused)
            self.assertEqual(view.work_id, work.pk, view.answer)
            self.assertEqual(Issue.objects.get(pk=opened.issue_id).current.status, expected)
        refused = ask(room, 'Reopen issue', view)
        self.assertEqual(refused.status, 'On hold', refused.answer)
        self.allow_reopening()
        preview = ask(room, 'Reopen issue; role: PM; next action: Review regression; evidence: requirements; '
                            'note: Same failure returned', view)
        self.assertIn('Confirm reopening', preview.answer)
        restarted = ask(room, 'Confirm reopening', preview)
        self.assertEqual(restarted.work_id, work.pk, restarted.answer)
        restored = Issue.objects.get(pk=opened.issue_id).current
        self.assertEqual(restored.status, 'Open')
        self.assertEqual(restored.next_action, 'Review regression')
        self.assertEqual(IssueClosureEntry.objects.count(), 2)

    def test_native_api_carries_the_next_action_and_revision_in_the_right_fields(self):
        from tests.helpers import rev
        from apps.pmo.models import Issue
        f = self.fixture
        closed = f.closed()
        self.allow_reopening()
        self.client.force_login(f.a)
        path = f'/api/v1/projects/{f.c.pk}/issues/{closed.issue_id}'
        payload = dict(action='reopen', state_id=closed.pk, case_revision=rev(f.c), evidence_id=f.fix.pk,
                       note='Source changed', role='PM', next_action='Review the new facts')
        result = self.client.post(path, payload, content_type='application/json')
        self.assertEqual(result.status_code, 201, result.content)
        self.assertEqual(Issue.objects.get(pk=closed.issue_id).current.next_action, payload['next_action'])
        self.assertNotEqual(self.client.post(path, payload, content_type='application/json').status_code, 201)


class IssueResolution(TestCase):
    def test_external_critical_fix_requires_team_response_source_and_root_cause(self):
        from tests.test_issue_team_resolution import IssueTeamResolutionTests
        from apps.pmo.issue_team_models import IssueTeamReply

        f = IssueTeamResolutionTests()
        f.setUp()
        assignment = f.prepared()
        room = conversation(f.a, f.c, 'tola')
        preview = ask(room, f'Resolve issue for work #{f.work.pk}; role: PM; responder: Sample Engineer; '
                            'channel: email; reply time: now; source reference: test-message-18; '
                            'evidence: requirements; fix proof: resolution; '
                            'note: Confirmed the correction; next step: Run regression tests')
        self.assertEqual(preview.state.get('asking'), 'root_cause_id', preview.answer)
        self.assertFalse(IssueTeamReply.objects.filter(operation='resolve').exists())
        check = ask(room, 'Root cause', preview)
        self.assertIn('Confirm issue resolution', check.answer)
        self.assertTrue(chat_lines.current(room, check.state))
        saved = ask(room, 'Confirm issue resolution', check)
        self.assertEqual(saved.work_id, f.work.pk, saved.answer)
        resolution = IssueTeamReply.objects.get(operation='resolve')
        self.assertEqual(resolution.assignment, assignment)
        self.assertEqual(resolution.state.status, 'Resolved')
        self.assertEqual(resolution.state.root_cause_id, f.root.pk)
        self.assertEqual(resolution.state.fix_id, f.fix.pk)
        self.assertFalse(resolution.state.closure_entries.exists())

    def test_milestone_block_never_completes_or_clears_the_issue(self):
        from tests.test_factory_issues import FactoryIssueTests
        from tests.helpers import signed, rev
        from apps.pmo.services import complete_milestone
        f = FactoryIssueTests()
        f.setUp()
        proof = signed(f.a, f.c)['completion']
        item = complete_milestone(f.a, f.c.pk, 'Delivery setup', proof.pk, rev(f.c))
        room = conversation(f.a, f.c, 'tola')
        evidence = f.e['requirements']
        prompt = ask(room, f'Link issue to a milestone for work #{f.work.pk}; milestone: Delivery setup; '
                           f'evidence: requirements v{evidence.version} #{evidence.pk}; reason: Delivery held')
        self.assertIn('Confirm milestone link', prompt.answer)
        linked = ask(room, 'Confirm milestone link', prompt)
        self.assertEqual(linked.work_id, f.work.pk, linked.answer)
        linked_view = ask(room, 'Show issue details', linked)
        self.assertIn(item.name, linked_view.answer)
        request = ask(room, f'Clear issue milestone block; evidence: requirements v{evidence.version} #{evidence.pk}; '
                            'reason: Independent delivery confirmed', linked_view)
        self.assertIn('Confirm milestone link', request.answer)
        removed = ask(room, 'Confirm milestone link', request)
        self.assertEqual(removed.work_id, f.work.pk, removed.answer)
        self.assertNotIn(item.name, ask(room, 'Show issue details', removed).answer)
        f.state.issue.refresh_from_db()
        self.assertEqual(f.state.issue.current_id, f.state.pk)
