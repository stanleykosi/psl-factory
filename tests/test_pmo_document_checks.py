"""PMO source access, policy, queue and citation invariants on PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, close_old_connections, connection, transaction
from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.utils import timezone

from adapters import commercial_client_response as witness_contract
from apps.agents import pmo_document_checks as checks
from apps.agents.models import CaseUpload, PMODocumentCheck
from apps.agents.specialists import validate_selection
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.pmo import changes
from apps.pmo.models import ChangeDecision
from tests.helpers import rev, setup_case, signed


class DocumentRules(SimpleTestCase):
    def test_fresh_leadership_install_includes_the_table_its_sql_uses(self):
        graph = MigrationLoader(None).graph
        self.assertIn(('identity', '0014_staff_role_work_scope'),
                      graph.forwards_plan(('workflows', '0103_leadership_department_scope')))
        plan = graph.forwards_plan(('agents', '0028_merge_pmo_and_conversations'))
        self.assertIn(('agents', '0026_pmo_document_check'), plan)
        self.assertIn(('agents', '0027_conversation_organisation'), plan)
        self.assertIn(('agents', '0026_assistant_operations'), plan)

    def test_source_access_needs_the_right_process_and_specialist(self):
        validate_selection(['P20'], ['A02'], ['pmo_signed_sow'])
        validate_selection(['P57', 'P61'], ['A02', 'A04'], ['plan', 'pmo_change_request'])
        for processes, roles, sources in (
            (['P57'], ['A02'], ['pmo_signed_sow']),
            (['P20'], ['A07'], ['pmo_signed_sow']),
            (['P61'], ['A04'], ['pmo_change_request']),
            (['P57'], ['A03'], ['plan', 'pmo_change_request']),
            (['P20'], ['A02'], ['plan', 'pmo_change_request']),
        ):
            with self.subTest(processes=processes, sources=sources), self.assertRaises(ValidationError):
                validate_selection(processes, roles, sources)

    def test_only_supplied_passages_can_be_cited_and_no_unread_text_is_truncated(self):
        uploads = checks.passages([('Paragraph 1', 'Add a dashboard')], 'U')
        sources = checks.passages([('Scope', 'No dashboard included')], 'A')
        finding = {'upload_id': 'U1', 'approved_id': 'A1', 'difference': 'Dashboard added', 'why': 'Scope increases'}
        answer = {'findings': [finding, finding], 'review_note': ''}
        result, _ = checks.verify_answer(answer, uploads, sources)
        self.assertEqual(len(result), 1)
        self.assertEqual((result[0]['upload'], result[0]['approved']), (uploads['U1'], sources['A1']))
        for error in ({'upload_id': 'U999'}, {'approved_id': 'A4'}, {'approve': True}, {'difference': ''}):
            with self.subTest(error=error), self.assertRaises(ValueError):
                checks.verify_answer({'findings': [finding | error], 'review_note': ''}, uploads, sources)
        with self.assertRaises(ValidationError):
            checks.passages([('Oversize', 'X' * (checks.MAX_TEXT + 1))], 'U')


class DocumentFixture:
    def setUp(self):
        actor, case = setup_case()
        signed(actor, case)
        for action in ('agent.extract', 'document.read', 'planning.read', 'change.manage', 'change.read'):
            Grant.objects.get_or_create(case=case, user=actor, action=action)
        source = add_evidence(actor, case.pk, 'change_request', 'A synthetic request.', 'synthetic:pmo-check')
        self.version = changes.log_change(actor, case.pk, 'CR-1', 'Standard', 'Reports', 'Add fields.',
                                          'Requested by client.', source.pk, rev(case))
        self.upload = CaseUpload.objects.create(case=case, actor=actor, name='request.pdf', size=10,
                                                key='1' * 64, sha256='2' * 64)
        self.actor, self.case = actor, case


class DocumentClaims(DocumentFixture, TestCase):
    def test_signed_file_belongs_to_the_recorders_project_even_on_older_rows(self):
        other, other_case = setup_case(username='other-recorder')
        witness = add_evidence(self.actor, self.case.pk, witness_contract.KIND,
                               'Synthetic legacy reference', 'synthetic:previous-witness')
        for index, (actor, case) in enumerate(((self.actor, other_case), (other, self.case))):
            upload = CaseUpload.objects.create(case=case, actor=actor, name='unrelated.pdf', size=10,
                                               key=str(index + 4) * 64, sha256='6' * 64)
            with self.assertRaises(PermissionDenied):
                checks.queue_signed(upload, witness)
            # Reproduce an inconsistent historical relationship without authorising it.
            PMODocumentCheck.objects.create(upload=upload, witness=witness)
        with self.assertNumQueries(1):
            self.assertEqual(checks.readback(self.actor, witness=witness), [])
        self.assertEqual(PMODocumentCheck.objects.filter(witness=witness).count(), 2)

    def test_earlier_result_is_preserved_without_reusing_unverified_findings(self):
        job = checks.queue_change(self.upload, self.version)
        # The first deployed result had no upload digest or model approval reference.
        previous = {
            'message': 'Earlier comparison', 'findings': [{'difference': 'Earlier private excerpt'}],
            'approved_digest': checks.approved_digest(*checks.source_records(job, self.actor)),
            'model': 'synthetic-previous-model', 'generation': 'synthetic-old-receipt',
        }
        PMODocumentCheck.objects.filter(pk=job.pk).update(status='complete', result=previous)
        row, = checks.readback(self.actor, version=self.version)
        self.assertEqual((row['status'], row['message'], row['findings']),
                         ('needs_review', checks.EARLIER_CHECK, []))
        job.refresh_from_db()
        self.assertEqual((job.status, job.result), ('complete', previous))
        self.assertFalse(checks.run_once())
        self.assertFalse(ChangeDecision.objects.exists())

    def test_operating_project_requires_current_approval_for_this_source_and_model(self):
        from apps.agents.specialist_memory import COMPONENT
        from apps.policy.project_use import ProjectUseForm
        from apps.policy.services import transition
        from tests.billing_helpers import evidence

        actor, case = setup_case(username='file-approval', synthetic=False)
        upload = CaseUpload(case=case, actor=actor)
        proof = evidence(actor, case, 'policy_decision', 'Synthetic project owner approval')
        model = 'synthetic-test-model'
        form = ProjectUseForm(actor, case, COMPONENT, {
            'proof': proof.pk, 'effective': timezone.now().isoformat(), 'model': model,
            'processes': ['P20'], 'roles': ['A02'], 'source_kinds': ['pmo_signed_sow'],
        })
        self.assertTrue(form.is_valid(), form.errors)
        policy = form.save(actor)
        transition(actor, policy.pk, 'validated')
        with self.assertRaisesMessage(ValidationError, checks.POLICY_HOLD):
            checks.comparison_authority(upload, None, model)
        transition(actor, policy.pk, 'active')
        route, approved = checks.comparison_authority(upload, None, model)
        self.assertEqual((route['process'], route['role'], approved), ('P20', 'A02', policy.pk))
        with self.assertRaisesMessage(ValidationError, checks.POLICY_HOLD):
            checks.comparison_authority(upload, self.version, model)
        with self.assertRaisesMessage(ValidationError, checks.POLICY_HOLD):
            checks.comparison_authority(upload, None, 'other-model')
        transition(actor, policy.pk, 'revoked')
        with self.assertRaisesMessage(ValidationError, checks.POLICY_HOLD):
            checks.comparison_authority(upload, None, model)

    def test_claim_is_unique_and_no_late_completion_can_replace_an_interruption(self):
        job = checks.queue_change(self.upload, self.version)
        self.assertEqual(checks.queue_change(self.upload, self.version), job)
        self.assertEqual(self.case.audit.filter(action='pmo.document_check_queued').count(), 1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            PMODocumentCheck.objects.create(upload=self.upload)
        self.assertEqual(checks.claim(), job)
        self.assertIsNone(checks.claim())
        PMODocumentCheck.objects.filter(pk=job.pk).update(started_at=timezone.now() - timedelta(minutes=8))
        job.refresh_from_db()
        self.assertIsNone(checks.claim())
        checks.finish(job, 'complete', {})
        job.refresh_from_db()
        self.assertEqual(job.status, 'needs_review')
        self.assertEqual(self.case.audit.filter(action='pmo.document_check_finished').count(), 1)
        self.assertFalse(ChangeDecision.objects.filter(version=self.version).exists())

    def test_unrelated_case_and_revoked_grant_do_not_expose_private_files(self):
        other, other_case = setup_case(username='other')
        unrelated = CaseUpload.objects.create(case=other_case, actor=other, name='other.pdf', size=10,
                                               key='3' * 64, sha256='4' * 64)
        with self.assertRaises(PermissionDenied):
            checks.queue_change(unrelated, self.version)
        checks.queue_change(self.upload, self.version)
        self.assertEqual(len(checks.readback(self.actor, version=self.version)), 1)
        self.assertEqual(checks.readback(other, version=self.version), [])
        Grant.objects.filter(case=self.case, user=self.actor, action='planning.read').update(active=False)
        self.assertFalse(checks.can_queue_change(self.actor, self.case, self.version))
        self.assertEqual(checks.readback(self.actor, version=self.version), [])
        self.assertTrue(checks.run_once())
        self.assertEqual(PMODocumentCheck.objects.get().status, 'needs_review')


class DocumentClaimConcurrency(DocumentFixture, TransactionTestCase):
    def test_two_workers_claim_one_file_once_and_skip_locked_rows(self):
        self.assertEqual(connection.vendor, 'postgresql')
        job = checks.queue_change(self.upload, self.version)
        gate = Barrier(2, timeout=20)

        def claim_next():
            close_old_connections()
            try:
                gate.wait()
                with transaction.atomic():
                    claimed = checks.claim()
                    # Both connections must return before either gives up its lock.
                    gate.wait()
                    return claimed.pk if claimed else None
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as workers:
            futures = [workers.submit(claim_next) for _ in range(2)]
            self.assertCountEqual([future.result(timeout=45) for future in futures], [job.pk, None])
        job.refresh_from_db()
        self.assertEqual(job.status, 'running')
        self.assertIsNotNone(job.started_at)
        self.assertFalse(ChangeDecision.objects.exists())
