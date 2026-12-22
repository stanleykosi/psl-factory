"""Chidi's accounting commands exercise the native Finance and factory services on PostgreSQL."""
import json
from types import SimpleNamespace
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from apps.agents import assistant, chat_accounting as chat, chat_operations
from apps.core.models import Audit, Case, Evidence
from apps.core.services import add_evidence
from apps.finance.models import FinanceReview, FinanceRun, FinanceSource, FinancialImport
from apps.identity.models import Grant
from apps.policy.services import register_reference, transition
from apps.workflows import factory, factory_accounting as accounts, factory_accounting_intake as intake
from apps.workflows.factory_accounting_corrections import LINKED
from apps.workflows.models import FactoryWork, HumanTask
from tests import factory_accounting_helpers, finance_analysis_helpers as finance
from tests import railway_accounting_source_return_seed as returned
from tests.helpers import activate, admit_department, rev
from tests.test_chat_lines import conversation
from tests.upload_helpers import stored_upload


def ask(room, text, prior=None, *, files=None):
    state = json.loads(json.dumps(prior.state if prior else {}))
    if files:
        state['attachments'] = files
    assert chat.matches(room, text, state), text
    answer = chat.handle(room, text, state, str(uuid4()), hint={'attached': True} if files else None)
    assert answer.kind == 'lines'
    json.dumps(answer.state)
    json.dumps(answer.display('accounting', '2026-12-14'))
    return answer


class Routing(SimpleTestCase):
    def test_explicit_requests_leave_reports_books_and_work_approvals_alone(self):
        chidi = SimpleNamespace(persona='chidi')
        for phrase in ('Upload a trial balance', 'Use an existing trial balance', 'Show my accounting submissions',
                       'Recheck accounting reviewers', 'Reassess accounting work #5', 'Upload corrected extract',
                       'Map a reviewed source', 'Resume accounting submission #6', 'Confirm source units'):
            self.assertTrue(chat.matches(chidi, phrase), phrase)
            self.assertFalse(chat.matches(SimpleNamespace(persona='tola'), phrase))
        for phrase in ('Show trial balance', 'Read QuickBooks trial balance', 'Generate management accounts',
                       'Start accounting preparation', 'Approve work #12', 'Confirm trial balance'):
            self.assertFalse(chat.matches(chidi, phrase), phrase)
        self.assertFalse(chat.matches(chidi, 'Generate a report', {'asking': 'proof'}))


class FinanceIntake(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor, cls.case, cls.proofs, cls.values, cls.config, cls.source, cls.template, cls.other = finance.fixture()
        cls.room = conversation(cls.actor, cls.case, 'chidi')

    def details(self):
        return (f"; entity: {self.source.entity}; period: 2026-10; currency: {self.source.batch.rows[0]['currency']}"
                f'; basis: {self.source.accounting_basis}; extracted at: {self.source.extracted_at.isoformat()}'
                f'; completeness: complete; control total: {self.source.control_total}; proof: {self.source.evidence_id}'
                '; reference: October-export')

    def upload(self, raw=None):
        body = raw or (self.values['csv'] + '\n').encode()
        item = stored_upload(self, self.case, self.actor, 'tb.csv', body)
        start = ask(self.room, 'Upload a trial balance' + self.details())
        self.assertEqual(start.upload_case_id, str(self.case.pk), start.answer)
        self.assertTrue(chat.current(self.room, start.state))
        # Even a caption containing the exact confirmation must stop at the proposal.
        proposal = ask(self.room, 'Confirm trial balance', start, files=[item.pk])
        self.assertEqual(proposal.state.get('asking'), 'confirm', proposal.answer)
        self.assertTrue(chat.needs_worker(self.room, 'Confirm trial balance', proposal.state))
        self.assertTrue(chat.current(self.room, proposal.state))
        return proposal

    def test_staff_chat_private_file_worker_and_idempotent_confirmation(self):
        lead, _ = admit_department(self.actor, self.case, 'finance-lead')
        room = conversation(lead, self.case, 'chidi')
        upload = stored_upload(self, self.case, lead, 'ledger.csv', (self.values['csv'] + '\n').encode())
        prompt = assistant.reserve(lead, room.pk, uuid4(), 'Upload a trial balance' + self.details())
        self.assertEqual(prompt.operation['tool'], 'accounting')
        self.assertEqual(prompt.operation['result']['upload_case_id'], str(self.case.pk), prompt.answer)
        received = assistant.reserve(lead, room.pk, uuid4(), 'My CSV', file_upload_ids=[upload.pk])
        self.assertEqual(received.status, 'queued')
        self.assertTrue(assistant.answer_claim(assistant.claim_turn(received.pk), 'no-model-needed'))
        received.refresh_from_db()
        self.assertEqual(received.operation['state']['asking'], 'confirm', received.answer)
        self.assertTrue(chat_operations.verified(received))
        self.assertFalse(Audit.objects.filter(action=intake.RECEIPT).exists())
        key = uuid4()
        turn = assistant.reserve(lead, room.pk, key, chat_operations.review_command(received))
        self.assertEqual(turn.status, 'queued')
        claim = assistant.claim_turn(turn.pk)
        self.assertTrue(assistant.answer_claim(claim, 'no-model-needed'))
        self.assertFalse(assistant.answer_claim(claim, 'no-model-needed'))
        replay = assistant.reserve(lead, room.pk, key, chat_operations.review_command(received))
        self.assertTrue(chat_operations.verified(replay))
        self.assertEqual(replay.operation['result']['kind'], 'lines')
        self.assertIn('Confirm source units', replay.operation['result']['suggestions'], replay.answer)
        self.assertEqual(Audit.objects.get(action=intake.RECEIPT).actor_id, lead.pk)

    def test_file_receipt_unit_successor_and_queued_work_without_approval(self):
        count = Evidence.objects.filter(case=self.case, kind='financial_input').count()
        proposal = self.upload()
        self.assertIn('October-export', proposal.answer)
        self.assertIn('tb.csv', proposal.answer)
        self.assertNotIn(self.values['csv'], json.dumps(proposal.state))
        ordinary_yes = ask(self.room, 'yes', proposal)
        self.assertEqual(ordinary_yes.state.get('asking'), 'confirm')
        self.assertFalse(Audit.objects.filter(action=intake.RECEIPT).exists())
        self.assertEqual(Evidence.objects.filter(case=self.case, kind='financial_input').count(), count)
        held = ask(self.room, 'Confirm trial balance', ordinary_yes)
        self.assertIn('Confirm source units', held.suggestions, held.answer)
        self.assertTrue(chat.current(self.room, held.state))
        self.assertFalse(chat.current(self.room, proposal.state))
        self.assertFalse(FactoryWork.objects.exists())
        original = Audit.objects.get(action=intake.RECEIPT, pk=held.state['receipt_id'])
        evidence = Evidence.objects.get(pk=original.data['request']['evidence_id'])
        self.assertEqual((evidence.body, evidence.created_by), (self.values['csv'] + '\n', self.actor))
        self.assertEqual(original.data['request']['source_evidence_id'], self.source.evidence_id)
        ask(self.room, 'Confirm trial balance', proposal)
        self.assertEqual(Audit.objects.filter(action=intake.RECEIPT).count(), 1)
        confirm = ask(self.room, 'Confirm source units', held)
        self.assertEqual(confirm.state.get('asking'), 'unit', confirm.answer)
        confirm = ask(self.room, 'Currency units as shown', confirm)
        confirm = ask(self.room, 'Option 1', confirm)
        confirm = ask(self.room, 'The notes under the original export specify individual units.', confirm)
        self.assertIn('Confirm unit declaration', confirm.suggestions, confirm.answer)
        started = ask(self.room, 'Confirm unit declaration', confirm)
        self.assertEqual(started.status, 'Work started', started.answer)
        work = FactoryWork.objects.get(pk=started.work_id)
        self.assertEqual(work.background_progress.status, 'queued')
        self.assertFalse(FinanceReview.objects.filter(source_id=started.state['source_id']).exists())
        self.assertEqual(intake.latest(original)['status'], 'source_units_needed')
        successor = Audit.objects.get(action=intake.RECEIPT, pk=started.state['receipt_id'])
        self.assertEqual(original.data['batch'], successor.data['batch'])
        self.assertNotEqual(original.pk, successor.pk)
        history = ask(self.room, f'Check accounting submission #{original.pk}')
        self.assertIn(f"Submission #{successor.pk}", history.answer)
        self.assertNotIn('Confirm source units', history.suggestions)

    def test_scoped_file_and_authority_checked_again_before_confirmation(self):
        prompt = ask(self.room, 'Upload a trial balance')
        private = stored_upload(self, self.case, self.other, 'private.csv', b'Private words')
        unavailable = ask(self.room, 'Here it is', prompt, files=[private.pk])
        self.assertEqual(unavailable.status, 'Access required')
        self.assertNotIn('private.csv', unavailable.answer)
        wrong = stored_upload(self, self.case, self.actor, 'notes.txt', b'non-csv')
        self.assertEqual(ask(self.room, 'Here', prompt, files=[wrong.pk]).upload_case_id, str(self.case.pk))
        proposal = self.upload()
        add_evidence(self.actor, self.case.pk, 'finance_source', 'Changed proof', 'synthetic:more', rev(self.case))
        self.assertFalse(chat.current(self.room, proposal.state))
        changed = ask(self.room, 'Confirm trial balance', proposal)
        self.assertIn('details changed', changed.answer)
        Grant.objects.filter(user=self.actor, case=self.case, action='finance.import').update(active=False)
        self.assertFalse(chat.current(self.room, changed.state))
        denied = ask(self.room, 'Confirm trial balance', changed)
        self.assertEqual(denied.status, 'Access required')
        self.assertFalse(Audit.objects.filter(action=intake.RECEIPT).exists())

    def test_configuration_hold_resumes_same_batch_then_waits_for_units(self):
        transition(self.actor, self.config['D06.source_schema_ref'].pk, 'revoked')
        held = ask(self.room, 'Confirm trial balance', self.upload())
        self.assertIn('Resume accounting submission', held.suggestions, held.answer)
        before = FinancialImport.objects.count()
        finance.policy(self.actor, self.case, 'D06.source_schema_ref',
                       {'columns': ['account', 'amount', 'currency', 'period']}, self.proofs['policy_decision'])
        resume = ask(self.room, 'Resume accounting submission', held)
        self.assertIn('Confirm submission recheck', resume.suggestions, resume.answer)
        result = ask(self.room, 'Confirm submission recheck', resume)
        self.assertEqual(result.state['receipt_id'], held.state['receipt_id'])
        self.assertIn('Confirm source units', result.suggestions)
        self.assertEqual(FinancialImport.objects.count(), before)
        self.assertFalse(FactoryWork.objects.exists())

    def test_declaring_thousands_is_not_conversion_authority(self):
        held = ask(self.room, 'Confirm trial balance', self.upload())
        proposal = ask(self.room, f'Confirm units; units: thousands; proof: {self.source.evidence_id}; '
                                  'note: The supplied source states amounts are in thousands.', held)
        awaiting = ask(self.room, 'Confirm unit declaration', proposal)
        self.assertEqual(awaiting.status, 'Conversion needed', awaiting.answer)
        self.assertNotIn('Confirm source units', awaiting.suggestions)
        self.assertFalse(FactoryWork.objects.exists())
        source = FinanceSource.objects.get(pk=awaiting.state['source_id'])
        rule = {'entity': source.entity, 'period': '2026-10', 'currency': source.batch.rows[0]['currency'],
                'feed': 'trial-balance', 'units': ['thousands_currency'], 'control_total_unit': 'as_declared_in_file',
                'adjustment_unit': 'major_currency'}
        activate(self.actor, self.case, 'D06.import_unit_conversion', rule, self.proofs['policy_decision'])
        recheck = ask(self.room, 'Resume it', awaiting)
        started = ask(self.room, 'Confirm submission recheck', recheck)
        self.assertEqual(started.status, 'Work started', started.answer)
        self.assertEqual(started.state['source_id'], source.pk)
        self.assertEqual(FinancialImport.objects.filter(pk=source.batch_id).count(), 1)

    def test_unknown_amount_stays_unknown_and_no_work_starts(self):
        currency = self.source.batch.rows[0]['currency']
        proposal = self.upload(f'account,amount,currency,period\nSAMPLE,,{currency},2026-10\n'.encode())
        result = ask(self.room, 'Confirm trial balance', proposal)
        self.assertEqual(result.status, 'Check the file', result.answer)
        self.assertIsNone(FinancialImport.objects.order_by('-pk').first().rows[0]['amount'])
        self.assertFalse(FactoryWork.objects.exists())
        self.assertFalse(FinanceRun.objects.exists())

    def test_existing_extract_and_reviewed_mapping_preserve_ledger_and_authority(self):
        proposal = ask(self.room, 'Use an existing trial balance' + self.details() +
                       f"; extract: {self.proofs['financial_input'].pk}")
        self.assertIn('Confirm trial balance', proposal.suggestions, proposal.answer)
        self.assertEqual(ask(self.room, 'Cancel', proposal).status, 'Cancelled')
        self.assertFalse(Audit.objects.filter(action=intake.RECEIPT).exists())
        mapping = ask(self.room, 'Map a reviewed source')
        self.assertIn('Confirm mapping', mapping.suggestions, mapping.answer)
        self.assertFalse(FinanceRun.objects.exists())
        answer = ask(self.room, 'Confirm mapping', mapping)
        self.assertIn('No ledger entry was posted', answer.answer)
        self.assertTrue(chat.current(self.room, answer.state))
        run = FinanceRun.objects.get(kind='mapping')
        self.assertFalse(run.result['ledger_posted'])
        self.assertEqual(run.source_id, self.source.pk)
        Grant.objects.filter(user=self.actor, case=self.case, action='finance.review').update(active=False)
        self.assertFalse(chat.current(self.room, answer.state))
        self.assertNotIn('Confirm mapping', ask(self.room, 'Map a reviewed source').suggestions)

    def test_reassess_only_with_native_controls_and_an_explicit_reason(self):
        prepared = factory_accounting_helpers.configured(
            self.actor, self.case, self.proofs, self.source, self.template, finance.METRICS)
        work = prepared['work']
        previous = work.source_head_id
        info = ask(self.room, f'Check accounting work #{work.pk}')
        self.assertIn('Reassess accounting work', info.suggestions, info.answer)
        self.assertNotIn('Recheck accounting reviewers', info.suggestions)
        proposal = ask(self.room, 'Reassess accounting work; reason: Check the supplied October inventory.', info)
        self.assertIn('Confirm reassessment', proposal.suggestions, proposal.answer)
        accepted = ask(self.room, 'Confirm reassessment', proposal)
        self.assertIn('request was recorded', accepted.answer)
        work.refresh_from_db()
        self.assertNotEqual(work.source_head_id, previous)
        self.assertEqual(accounts.inputs(work)['source'], self.source.pk)
        self.assertEqual(Audit.objects.filter(action='factory.accounting_rechecked').count(), 1)
        ask(self.room, 'Confirm reassessment', proposal)
        self.assertEqual(Audit.objects.filter(action='factory.accounting_rechecked').count(), 1)


class ReviewerRouting(TestCase):
    def test_explicit_recheck_routes_only_to_the_newly_eligible_independent_reviewer(self):
        actor, case, proof, values, _, source, template, _ = finance.fixture(review=False)
        room = conversation(actor, case, 'chidi')
        for rule in values['authority']['finance']:
            if rule['purpose'] == 'source':
                rule['allow_preparer_review'] = False
        decision = proof['policy_decision']
        finance.policy(actor, case, 'D05.decision_action_matrix', values['authority'], decision)
        work = factory_accounting_helpers.configured(actor, case, proof, source, template, finance.METRICS)['work']
        factory.run_until_wait(work.pk)
        current = ask(room, f'Check accounting work #{work.pk}')
        self.assertIn('Recheck accounting reviewers', current.suggestions, current.answer)
        self.assertIn(f'Show the review packet for work #{work.pk}', current.suggestions)
        task = HumanTask.objects.get(case=case, status='open', context__purpose='mapping')
        task = accounts.claim(actor, task.pk, task.revision)
        accounts.decide(actor, task.pk, task.revision, 'approve', proof['finance_review'].pk,
                        'Reviewed the unchanged mapping independently of source routing.')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        head = work.source_head_id
        reviewer = get_user_model().objects.create_user('synthetic-independent-source-reviewer')
        Grant.objects.bulk_create([Grant(case=case, user=reviewer, action=value) for value in
                                   ('case.read', 'finance.read', 'factory.read', 'finance.review')])
        ref = register_reference(actor, case.pk, 'synthetic:independent-source-review',
                                 'schema:psl/role-assignment/v1', {'role': 'Finance', 'user_id': reviewer.pk}, decision.pk)
        activate(actor, case, 'D05.role_principal_assignments', ['finance:human', ref.ref], decision)
        proposal = ask(room, f'Recheck accounting reviewers for work #{work.pk}')
        self.assertIn('Confirm reviewer check', proposal.suggestions, proposal.answer)
        result = ask(room, 'Confirm reviewer check', proposal)
        self.assertIn('request was recorded', result.answer)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.source_head_id, head)
        routed = HumanTask.objects.get(case=case, status='open', context__purpose='source')
        self.assertEqual([person['id'] for person in routed.context['packet']['candidates']], [reviewer.pk])
        self.assertFalse(FinanceReview.objects.filter(source=source, purpose='source').exists())


class CorrectedExtract(TestCase):
    def test_returned_source_pins_original_scope_and_needs_a_fresh_independent_decision(self):
        case = Case.objects.create(tenant='synthetic-accounting', title='October accounts', kind='project', synthetic=True)
        maker = get_user_model().objects.create_user('sample-account-maker')
        reviewer = get_user_model().objects.create_user('sample-account-reviewer')
        sample = returned.prepare_original(case, maker, reviewer, {}).data
        Grant.objects.create(user=maker, case=case, action='agent.extract')
        room = conversation(maker, case, 'chidi')
        work = FactoryWork.objects.get(pk=sample['work'])
        task = HumanTask.objects.get(pk=sample['source_task'])
        task = accounts.claim(reviewer, task.pk, task.revision)
        return_review = accounts.decide(reviewer, task.pk, task.revision, 'return',
                                        sample['review_proof'], returned.RETURN_REASON)
        status = ask(room, f'Check accounting work #{work.pk}')
        self.assertIn('Upload corrected extract', status.suggestions, status.answer)
        prompt = ask(room, 'Upload corrected extract', status)
        self.assertEqual(prompt.upload_case_id, str(case.pk))
        self.assertIn(returned.RETURN_REASON, prompt.answer)
        csv = (settings.BASE_DIR / returned.CSV_PATH).read_bytes()
        upload = stored_upload(self, case, maker, 'corrected.csv', csv)
        fields = (f"extracted at: {sample['extracted_at']}; proof: {sample['extraction_proof']}; completeness: complete;"
                  f" control total: {returned.CORRECTED_TOTAL}; reference: Corrected-October")
        mismatch = ask(room, fields + '; period: 2026-08', prompt, files=[upload.pk])
        self.assertNotIn('Confirm corrected extract', mismatch.suggestions)
        self.assertFalse(Audit.objects.filter(action=intake.RECEIPT).exists())
        proposal = ask(room, fields, prompt, files=[upload.pk])
        self.assertIn('Confirm corrected extract', proposal.suggestions, proposal.answer)
        held = ask(room, 'Confirm corrected extract', proposal)
        self.assertIn('Confirm source units', held.suggestions, held.answer)
        check = ask(room, f"Confirm source units; units: Currency units as shown; proof: {sample['extraction_proof']}; "
                          "note: The corrected export shows whole currency units.", held)
        started = ask(room, 'Confirm unit declaration', check)
        self.assertEqual(started.status, 'Work started', started.answer)
        self.assertNotEqual(started.work_id, work.pk)
        linked = Audit.objects.get(action=LINKED, case=case)
        self.assertEqual(linked.data['return_decision'], return_review.pk)
        self.assertEqual(linked.data['work'], started.work_id)
        factory.run_until_wait(started.work_id)
        source = FinanceSource.objects.get(pk=started.state['source_id'])
        self.assertTrue(HumanTask.objects.filter(context__work=started.work_id, context__purpose='source', status='open').exists())
        self.assertFalse(FinanceReview.objects.filter(source=source).exists())
        self.assertEqual(FinanceReview.objects.get(pk=return_review.pk).verdict, 'return')
