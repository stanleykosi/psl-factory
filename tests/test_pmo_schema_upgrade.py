"""Exercise both deployed migration histories using only isolated PostgreSQL test data."""

from datetime import timedelta

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

from apps.agents.assistant_models import AssistantConversation
from apps.agents.models import AssistantBookCache, CaseUpload, PMODocumentCheck
from apps.core.services import add_evidence
from tests.helpers import setup_case


BASE = ('agents', '0025_specialist_reading_provenance')
PMO = ('agents', '0026_pmo_document_check')
CHAT = ('agents', '0027_conversation_organisation')
JOIN = ('agents', '0028_merge_pmo_and_conversations')


class PMOUpgradeTests(TransactionTestCase):
    def setUp(self):
        self.assertEqual(connection.vendor, 'postgresql')
        self.assertTrue(connection.settings_dict['NAME'].startswith('test_'))
        executor = MigrationExecutor(connection)
        self.leaves = executor.loader.graph.leaf_nodes()
        self.addCleanup(self.restore)
        executor.migrate([BASE])

    def restore(self):
        MigrationExecutor(connection).migrate(self.leaves)

    def test_chat_only_install_adds_document_queue_without_replacing_conversations(self):
        state = MigrationExecutor(connection).migrate([CHAT])
        actor, case = setup_case()
        pinned_at = timezone.now()
        thread = state.apps.get_model('agents', 'AssistantConversation').objects.create(
            actor_id=actor.pk, case_id=case.pk, persona='pmo', custom_title='Synthetic scope', pinned_at=pinned_at,
        )
        cache = state.apps.get_model('agents', 'AssistantBookCache')
        cache.objects.create(key='sample', sealed='synthetic-value', expires_at=timezone.now() + timedelta(hours=1))
        executor = MigrationExecutor(connection)
        plan = [(m.app_label, m.name) for m, backwards in executor.migration_plan([JOIN]) if not backwards]
        self.assertEqual(plan, [PMO, JOIN])
        executor.migrate([JOIN])
        saved = AssistantConversation.objects.get(pk=thread.pk)
        self.assertEqual((saved.actor_id, saved.case_id, saved.custom_title, saved.pinned_at, saved.updated_at),
                         (actor.pk, case.pk, 'Synthetic scope', pinned_at, thread.updated_at))
        self.assertEqual(AssistantBookCache.objects.get(pk='sample').sealed, 'synthetic-value')
        self.assertFalse(PMODocumentCheck.objects.exists())

    def test_earlier_pmo_install_keeps_the_original_check_through_chat_and_merge(self):
        state = MigrationExecutor(connection).migrate([PMO])
        actor, case = setup_case()
        proof = add_evidence(actor, case.pk, 'policy_decision', 'Synthetic witness', 'synthetic:upgrade')
        upload = CaseUpload.objects.create(case=case, actor=actor, name='sample.pdf',
                                           key='synthetic-upgrade', sha256='b' * 64, size=128)
        check = state.apps.get_model('agents', 'PMODocumentCheck')
        row = check.objects.create(upload_id=upload.pk, witness_id=proof.pk)
        with connection.cursor() as cursor:
            cursor.execute("SELECT 'agents_pmodocumentcheck'::regclass::oid")
            table_id = cursor.fetchone()[0]
        # Design already recorded both branches independently. It only needs the merge.
        MigrationExecutor(connection).migrate([CHAT, PMO])
        executor = MigrationExecutor(connection)
        self.assertEqual([(m.name, backwards) for m, backwards in executor.migration_plan([JOIN])],
                         [(JOIN[1], False)])
        executor.migrate([JOIN])
        with connection.cursor() as cursor:
            cursor.execute("SELECT 'agents_pmodocumentcheck'::regclass::oid")
            self.assertEqual(cursor.fetchone()[0], table_id)
        saved = PMODocumentCheck.objects.get(pk=row.pk)
        self.assertEqual((saved.upload_id, saved.witness_id, saved.status), (upload.pk, proof.pk, 'queued'))
        self.assertFalse(MigrationExecutor(connection).migration_plan([JOIN]))
