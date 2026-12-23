"""PMO Lead multi-turn project migration in Tola chat: classify, confirm, provision, and verify Admin visibility."""
from datetime import timedelta
import json
import os
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from adapters import openrouter
from apps.agents import assistant, chat_project_migration, upload_views
from apps.core.evidence_access import public_evidence, public_timeline
from apps.core.models import Audit, Case, Evidence
from apps.identity import intake as identity, staff, teams
from apps.agents.chat_operations import review_command
from tests.helpers import rev
from apps.pmo import project_migration
from . import test_chat_operations as ops


def _call(name, **args):
    return {'role': 'assistant', 'content': None, 'tool_calls': [
        {'id': name, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}]}


def _answer(text):
    return {'role': 'assistant', 'content': text}


@patch.dict(os.environ, {'PSL_OPENROUTER_COORDINATION': '0', 'OPENROUTER_MODEL': 'mock/flash',
                         'OPENROUTER_API_KEY': 'fixture', 'PSL_PMO_REASONING': '1'})
class PMOProjectMigrationTests(TestCase):
    sample = ops.OperationTests.sample
    setUpTestData = classmethod(sample.setUpTestData.__func__)

    def setUp(self):
        ops.OperationTests.setUp(self)
        self.team = teams.create_team(self.admin, self.case.pk, 'pmo-lead', 'Migration')
        self.pmo_lead = self._invite(self.admin, 'lead')
        # Grant technical TenantAuthority to create project workspaces (matching production PMO Lead).
        self.admin.is_superuser = True
        self.admin.save(update_fields=['is_superuser'])
        identity.provision(
            self.admin,
            self.pmo_lead,
            self.case.tenant,
            {
                'format': 'psl.tenant-access/v3',
                'create_cases': True,
                'manage_access': False,
                'kinds': ['project'],
                'allowed_actions': ['case.read', 'evidence.add', 'document.read', 'rfp.read', 'rfp.intake'],
                'initial_actions': ['case.read', 'evidence.add', 'document.read', 'rfp.read', 'rfp.intake'],
                'classification': 'synthetic' if self.case.synthetic else 'operational',
            },
            timezone.now() + timedelta(days=30),
            True,
            'PMO Lead project migration test authority',
        )
        self.tola_room = assistant.AssistantConversation.objects.create(
            actor=self.pmo_lead, case=self.case, persona='tola', scope='department',
        )

    def _invite(self, issuer, mode):
        name = 'pmo-' + mode
        _, token = staff.invite_person(issuer, self.case.pk, name, name, name + '@example.test',
                                       rev(self.case), role='pmo-lead', mode=mode, team_id=self.team.pk)
        return staff.accept(token, 'Synthetic migration test 893!')

    def _run_turn(self, actor, conversation, text, *, files=None):
        turn = assistant.reserve(actor, conversation.pk, uuid4(), text, file_upload_ids=files or [])
        if turn.status == 'queued':
            claimed = assistant.claim_turn(turn.pk)
            self.assertIsNotNone(claimed)
            assistant.answer_claim(claimed, 'mock/flash')
            turn.refresh_from_db()
        return turn

    def test_pmo_lead_multi_turn_migration_classifies_provisions_and_is_visible_to_admin(self):
        sow_upload = upload_views.upload_file(
            self.pmo_lead, self.tola_room.case,
            SimpleUploadedFile('acme-sow.txt', b'Scope of Work for Acme Core Banking Upgrade. Total value NGN 45M.', content_type='text/plain'),
        )
        plan_upload = upload_views.upload_file(
            self.pmo_lead, self.tola_room.case,
            SimpleUploadedFile('acme-plan.csv', b'milestone,target_date,status\nDiscovery,2026-11-15,completed\nUAT,2027-01-20,in_progress\n', content_type='text/csv'),
        )
        cases_before = Case.objects.count()

        # Turn 1: PMO Lead uploads SOW + Plan; Tola checks migration_guide and asks for missing Costing.
        turn1_calls = [
            _call('migration_guide'),
            _answer('I classified acme-sow.txt as SOW and acme-plan.csv as Project Plan. Please attach the Costing sheet if you have it.'),
        ]
        with patch.object(openrouter, 'chat_step', side_effect=turn1_calls):
            t1 = self._run_turn(self.pmo_lead, self.tola_room, 'Migrate Acme Core Banking from these files', files=[sow_upload.pk, plan_upload.pk])
        self.assertEqual(t1.status, 'answered')
        guide = next(g['value'] for g in t1.operation['state']['evidence'] if g['kind'] == 'migration_guide')
        self.assertEqual(guide['scope']['conversation'], str(self.tola_room.pk))
        self.assertTrue(guide['observed_at'])
        self.assertEqual(Case.objects.count(), cases_before)

        # Turn 2: PMO Lead attaches Costing sheet; Tola proposes full migration across all 3 accumulated uploads.
        cost_upload = upload_views.upload_file(
            self.pmo_lead, self.tola_room.case,
            SimpleUploadedFile('acme-costing.csv', b'item,amount_ngn\nEngineering,30000000\nQA,15000000\n', content_type='text/csv'),
        )
        def propose(*args, **kwargs):
            guide = chat_project_migration.guide_payload(self.tola_room)
            handles = {row['name']: row['handle'] for row in guide['accumulated_uploads']}
            return _call(
                'propose_project_migration',
                project_name='Acme Core Banking Upgrade',
                client_name='Acme Bank',
                current_phase='delivery',
                files=[
                    {'handle': handles[sow_upload.name], 'slot': 'sow', 'note': 'Master SOW'},
                    {'handle': handles[plan_upload.name], 'slot': 'plan', 'note': 'Delivery schedule'},
                    {'handle': handles[cost_upload.name], 'slot': 'costing', 'note': 'Approved budget'},
                ],
                milestones=[
                    {'name': 'Discovery', 'status': 'completed_pending_proof', 'target_date': '2026-11-15'},
                    {'name': 'UAT', 'status': 'in_progress', 'target_date': '2027-01-20', 'note': 'Check UAT owner'},
                ],
                missing_items=['Signed SOW copy (signature)', 'Discovery completion sign-off'],
                summary='Migrated active delivery project with SOW, Plan and Costing.',
            )
        calls = iter([_call('migration_guide'), None])
        with patch.object(openrouter, 'chat_step', side_effect=lambda *a, **kw: next(calls) or propose()):
            t2 = self._run_turn(self.pmo_lead, self.tola_room, 'Here is the costing sheet, prepare the migration', files=[cost_upload.pk])
        self.assertEqual(t2.status, 'answered')
        self.assertEqual((t2.operation.get('result') or {}).get('status'), 'Check before I proceed')
        self.assertIn('Confirm project migration', (t2.operation.get('result') or {}).get('suggestions') or [])
        self.assertIn('Check UAT owner', t2.answer)
        self.assertIn('Master SOW', t2.answer)
        for text in ('Acme Bank', 'Delivery schedule', 'Approved budget', 'completed_pending_proof',
                     'Discovery completion sign-off', '2027-01-20', 'Migrated active delivery project'):
            self.assertIn(text, t2.answer)
        # Still zero new projects created before explicit confirmation.
        self.assertEqual(Case.objects.count(), cases_before)

        # Turn 3: PMO Lead confirms -> project created, all 3 files classified into native Evidence slots, Admin sees it.
        with self.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
            self._run_turn(self.pmo_lead, self.tola_room, 'yesconfirm migration')
        t3 = self._run_turn(self.pmo_lead, self.tola_room, review_command(t2))
        self.assertEqual(t3.status, 'answered')
        self.assertEqual((t3.operation.get('result') or {}).get('status'), 'Project migrated')
        self.assertEqual(Case.objects.count(), cases_before + 1)
        self.assertIn('Skipped or pending setup', t3.answer)

        migrated = Case.objects.get(title='Acme Core Banking Upgrade', kind='project')
        kinds = set(public_evidence(migrated.evidence.all()).values_list('kind', flat=True))
        self.assertTrue({'sow', 'plan', 'costing', 'project_migration_manifest'} <= kinds)
        # Audit event on migrated project and visible in public_timeline for Admin.
        proj_audit = Audit.objects.filter(case=migrated, action='pmo.project_migrated').first()
        self.assertIsNotNone(proj_audit)
        self.assertEqual(proj_audit.data['filed_count'], 3)
        self.assertTrue(public_timeline(migrated).filter(pk=proj_audit.pk).exists())

    def test_setup_summary_distinguishes_applied_and_pending_components(self):
        summary = chat_project_migration._setup_summary(dict(
            rules_applied=3, rules_pending=2, templates_copied=1, roles_synced=False, signature_applied=True))
        applied, pending = summary.splitlines()
        self.assertIn('organisation rules (3)', applied)
        self.assertIn('templates (1)', applied)
        self.assertIn('client signature rule', applied)
        self.assertIn('rules needing project values (2)', pending)
        self.assertIn('staff roles', pending)

    def test_migration_rejects_foreign_thread_duplicate_and_changed_attachment(self):
        upload = upload_views.upload_file(self.pmo_lead, self.case, SimpleUploadedFile('sow.txt', b'private'))
        other = assistant.AssistantConversation.objects.create(actor=self.pmo_lead, case=self.case,
                                                               persona='tola', scope='department')
        for room in (other, self.tola_room):
            room.turns.create(question='file', operation={'tool': 'guidance', 'files': [upload.pk]}, status='answered')
        def item(room):
            return dict(handle=chat_project_migration.thread_uploads(room)[0]['handle'], slot='sow')
        def propose(files):
            return chat_project_migration.propose(self.tola_room, project_name='Example',
                                                  current_phase='planning', files=files)
        own = item(self.tola_room)
        for files in ([item(other)], [own, own], [dict(upload_id=upload.pk, slot='sow')]):
            with self.assertRaises(ValidationError):
                propose(files)
        preview = propose([own])
        self.tola_room.turns.update(operation={'tool': 'guidance', 'files': []})
        with self.assertRaises(ValidationError):
            chat_project_migration.handle(self.tola_room, 'Confirm project migration', preview.state, str(uuid4()))

    def test_cancel_creates_nothing(self):
        doc = upload_views.upload_file(
            self.pmo_lead, self.tola_room.case,
            SimpleUploadedFile('draft-sow.txt', b'Draft SOW content', content_type='text/plain'),
        )
        cases_before = Case.objects.count()
        with patch.object(openrouter, 'chat_step', side_effect=lambda *a, **kw:
            _call('propose_project_migration', project_name='Cancel Me Project', current_phase='planning',
                  files=[{'handle': chat_project_migration.thread_uploads(self.tola_room)[0]['handle'], 'slot': 'sow'}])):
            t1 = self._run_turn(self.pmo_lead, self.tola_room, 'Migrate Cancel Me Project', files=[doc.pk])
        self.assertEqual((t1.operation.get('result') or {}).get('status'), 'Check before I proceed')
        t2 = self._run_turn(self.pmo_lead, self.tola_room, 'Cancel')
        self.assertEqual((t2.operation.get('result') or {}).get('status'), 'Cancelled')
        self.assertEqual(Case.objects.count(), cases_before)

    def test_pmo_member_and_finance_lead_cannot_migrate_projects(self):
        member = self._invite(self.pmo_lead, 'member')
        member_room = assistant.AssistantConversation.objects.create(
            actor=member, case=self.case, persona='tola', scope='department',
        )
        self.assertFalse(chat_project_migration.can_migrate(member_room))
        offered_tools = []
        with patch.object(openrouter, 'chat_step', side_effect=lambda m, msgs, tools, **kw: (offered_tools.extend(t['function']['name'] for t in tools), _answer('Only PMO Lead can migrate projects.'))[1]):
            self._run_turn(member, member_room, 'Can I migrate a project?')
        self.assertNotIn('migration_guide', offered_tools)
        self.assertNotIn('propose_project_migration', offered_tools)
        with self.assertRaises(PermissionDenied):
            project_migration.migrate_project(
                member, tenant=self.case.tenant, synthetic=self.case.synthetic,
                operation_key=uuid4(), project_name='Blocked', current_phase='planning',
                uploads_with_slots=[{'upload_id': 1, 'slot': 'sow'}],
            )
        # Finance Lead also cannot migrate PMO projects.
        with self.assertRaises(PermissionDenied):
            project_migration.migrate_project(
                self.lead, tenant=self.case.tenant, synthetic=self.case.synthetic,
                operation_key=uuid4(), project_name='Blocked Finance', current_phase='planning',
                uploads_with_slots=[{'upload_id': 1, 'slot': 'sow'}],
            )


class DirectMigrationTests(TransactionTestCase):
    sample = ops.OperationTests.sample
    _invite = PMOProjectMigrationTests._invite

    def setUp(self):
        self.sample.setUpTestData.__func__(type(self))
        PMOProjectMigrationTests.setUp(self)

    def test_direct_extraction_is_outside_atomic_and_receipt_is_idempotent(self):
        upload = upload_views.upload_file(self.pmo_lead, self.case,
            SimpleUploadedFile('plan.txt', b'Planning note', content_type='text/plain'))
        data = dict(tenant=self.case.tenant, synthetic=self.case.synthetic, operation_key=str(uuid4()),
                    project_name='Migration test', current_phase='planning', summary='Initial',
                    uploads_with_slots=[dict(upload_id=upload.pk, slot='plan', sha256=upload.sha256)])
        extract = project_migration._extract_bounded

        def observe(*args, **kwargs):
            self.assertFalse(connection.in_atomic_block)
            return extract(*args, **kwargs)

        def counts():
            return (Evidence.objects.count(), Evidence.objects.filter(kind='project_migration_manifest').count(),
                    Audit.objects.count(), Case.objects.count())

        with patch.object(project_migration, '_extract_bounded', side_effect=observe) as parser:
            result = project_migration.migrate_project(self.pmo_lead, **data)
            before = counts()
            self.assertEqual(project_migration.migrate_project(self.pmo_lead, **data), result)
            with self.assertRaises(ValidationError):
                project_migration.migrate_project(self.pmo_lead, **{**data, 'summary': 'Changed'})
            parser.assert_called_once()
        self.assertEqual(counts(), before)
        receipt = project_migration.ProjectMigrationReceipt.objects.get(operation_key=data['operation_key'])
        self.assertEqual(receipt.result, result)
        self.assertEqual(receipt.manifest_id, result['manifest_evidence_id'])
        self.assertEqual(str(receipt.project_id), result['case_id'])
        self.assertEqual(receipt.actor, self.pmo_lead)
        with self.assertRaises(DatabaseError), transaction.atomic():
            project_migration.ProjectMigrationReceipt.objects.filter(pk=receipt.pk).update(result={})
